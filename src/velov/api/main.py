"""API de serving du modèle Vélo'v.

Endpoints :
    GET  /health            liveness : le process répond (ne dépend pas du modèle)
    GET  /ready             readiness : le modèle est chargé, on peut recevoir du trafic
    GET  /v1/model          métadonnées du modèle servi
    POST /v1/predict        une prédiction
    POST /v1/predict/batch  jusqu'à 1000 prédictions
    GET  /metrics           métriques Prometheus (S6), bloqué par le proxy, lu par Prometheus sur api:8000

Horodatage : les timestamps entrants doivent porter un fuseau ; ils sont normalisés en UTC
(voir schemas.py) et les réponses sont en UTC.

Configuration (variables d'environnement, jamais en dur dans le code) :
    MODEL_DIR     dossier contenant model.joblib et metadata.json (défaut : models)
    MODEL_FORMAT  joblib (défaut) ou onnx, après python -m velov.export_onnx (S5)
    DATABASE_URL  optionnel ; si défini, chaque prédiction est journalisée (S2)
    LOG_MODE      sync (défaut) : écriture en base avant la réponse ; background : après l'envoi de la
                  réponse, en BackgroundTasks ; batch : file et écriture par lots dans un thread
                  (extension, docs/extension.md)

Lancement :
    uvicorn velov.api.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from prometheus_client import Info
from prometheus_fastapi_instrumentator import Instrumentator

from velov.api import storage
from velov.api.schemas import (
    BatchPredictionRequest,
    BatchPredictionResponse,
    PredictionRequest,
    PredictionResponse,
)
from velov.features import FEATURES, add_features
from velov.train import METADATA_FILENAME, sha256_of

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("velov.api")

# État du service, rempli au démarrage.
STATE: dict = {"model": None, "metadata": None, "engine": None, "log_mode": "sync", "writer": None}
LOG_MODES = ("sync", "background", "batch")

# velov_model_info{model_version="..."} 1 : le panneau « Modèle servi » de Grafana lit la version ici.
MODEL_INFO = Info("velov_model", "Modèle servi par l'API")

# Seaux de latence de http_request_duration_seconds. Ceux par défaut (0,1 ; 0,5 ; 1 s) n'ont pas de
# seau à 0,2 s : impossible alors de compter les requêtes sous le SLO de 200 ms (runbook, section 6).
LATENCY_BUCKETS = (0.05, 0.1, 0.2, 0.5, 1, 2)


def load_model(model_dir: Path) -> tuple[object, dict]:
    """Charge le modèle APRÈS avoir vérifié son empreinte.

    joblib/pickle exécute du code au chargement : on ne charge qu'un artefact dont
    l'empreinte correspond à celle enregistrée à l'entraînement.
    """
    metadata_path = model_dir / METADATA_FILENAME
    if not metadata_path.exists():
        raise FileNotFoundError(f"{metadata_path} introuvable")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    model_path = model_dir / metadata["artifact"]["file"]
    actual = sha256_of(model_path)
    if actual != metadata["artifact"]["sha256"]:
        raise RuntimeError(f"Empreinte invalide pour {model_path} : artefact modifié ou corrompu")
    return joblib.load(model_path), metadata


def load_engine(model_dir: Path) -> tuple[object, dict]:
    """Charge le moteur choisi par MODEL_FORMAT : joblib (défaut) ou onnx (S5).

    Les deux exposent predict(DataFrame). Pour ONNX, l'empreinte du fichier .onnx est vérifiée
    comme celle du joblib ; l'export (velov.export_onnx) l'a écrite dans metadata.json.
    """
    fmt = os.getenv("MODEL_FORMAT", "joblib")
    if fmt == "joblib":
        model, metadata = load_model(model_dir)
    elif fmt == "onnx":
        metadata = json.loads((model_dir / METADATA_FILENAME).read_text(encoding="utf-8"))
        if "onnx" not in metadata:
            raise RuntimeError("metadata.json sans section onnx : lancer python -m velov.export_onnx")
        onnx_path = model_dir / metadata["onnx"]["file"]
        if sha256_of(onnx_path) != metadata["onnx"]["sha256"]:
            raise RuntimeError(f"Empreinte invalide pour {onnx_path} : artefact modifié ou corrompu")
        from velov.export_onnx import OnnxPredictor  # onnxruntime n'est importé que si on le sert

        model = OnnxPredictor(onnx_path)
    else:
        raise ValueError(f"MODEL_FORMAT inconnu : {fmt!r} (joblib ou onnx)")
    return model, {**metadata, "served_format": fmt}


@asynccontextmanager
async def lifespan(app: FastAPI):
    model_dir = Path(os.getenv("MODEL_DIR", "models"))
    try:
        STATE["model"], STATE["metadata"] = load_engine(model_dir)
        MODEL_INFO.info(
            {
                "model_version": STATE["metadata"]["model_version"],
                "format": STATE["metadata"]["served_format"],
            }
        )
        logger.info(
            "Modèle %s chargé depuis %s (%s)",
            STATE["metadata"]["model_version"],
            model_dir,
            STATE["metadata"]["served_format"],
        )
    except Exception:
        # Le process démarre quand même : /health répond, /ready signale le problème.
        logger.exception("Échec du chargement du modèle depuis %s", model_dir)

    log_mode = os.getenv("LOG_MODE", "sync")
    if log_mode not in LOG_MODES:
        raise ValueError(f"LOG_MODE inconnu : {log_mode!r} (sync, background ou batch)")
    STATE["log_mode"] = log_mode

    database_url = os.getenv("DATABASE_URL")
    if database_url:
        try:
            STATE["engine"] = storage.init(database_url)
            logger.info("Journalisation des prédictions activée (%s)", log_mode)
        except Exception:
            logger.exception("Base de données indisponible : journalisation désactivée")
    if log_mode == "batch" and STATE["engine"] is not None:
        STATE["writer"] = storage.BatchWriter(STATE["engine"])
        STATE["writer"].start()
    yield
    if STATE["writer"] is not None:
        STATE["writer"].stop()  # arrêt propre : les lignes encore en file sont écrites
    STATE.update(model=None, metadata=None, engine=None, writer=None)


app = FastAPI(
    title="Vélo'v availability API",
    version="1.0.0",
    description="Prédit le nombre de vélos disponibles dans 1 h, par station.",
    lifespan=lifespan,
)

# Compteur http_requests_total (handler, method, status groupé en 2xx/4xx/5xx) et histogramme
# http_request_duration_seconds (handler, method). /metrics ne se mesure pas lui-même.
Instrumentator(excluded_handlers=["/metrics"]).instrument(app, latency_lowr_buckets=LATENCY_BUCKETS).expose(
    app, include_in_schema=False
)


@app.middleware("http")
async def add_process_time(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - start) * 1000:.2f}"
    return response


@app.get("/health", tags=["ops"])
def health() -> dict:
    return {"status": "ok"}


@app.get("/ready", tags=["ops"])
def ready() -> dict:
    if STATE["model"] is None:
        raise HTTPException(status_code=503, detail="Modèle non chargé")
    return {"status": "ready", "model_version": STATE["metadata"]["model_version"]}


@app.get("/v1/model", tags=["model"])
def model_info() -> dict:
    if STATE["metadata"] is None:
        raise HTTPException(status_code=503, detail="Modèle non chargé")
    return STATE["metadata"]


def _predict(items: list[PredictionRequest]) -> list[PredictionResponse]:
    if STATE["model"] is None:
        raise HTTPException(status_code=503, detail="Modèle non chargé")
    raw = pd.DataFrame([item.model_dump() for item in items])
    features = add_features(raw)[FEATURES]  # même fonction qu'à l'entraînement
    preds = np.clip(STATE["model"].predict(features), 0, raw["capacity"].to_numpy())
    version = STATE["metadata"]["model_version"]
    return [
        PredictionResponse(
            station_id=item.station_id,
            target_timestamp=item.timestamp + timedelta(hours=1),
            predicted_bikes=round(float(p), 2),
            model_version=version,
        )
        for item, p in zip(items, preds, strict=True)
    ]


def _log(items: list[PredictionRequest], responses: list[PredictionResponse]) -> None:
    if STATE["engine"] is None:
        return
    try:
        storage.log_predictions(STATE["engine"], items, responses)
    except Exception:
        # La journalisation ne doit jamais faire échouer une prédiction.
        logger.exception("Échec de la journalisation des prédictions")


def _journal(tasks: BackgroundTasks, items: list[PredictionRequest], responses: list[PredictionResponse]) -> None:
    """sync : le client attend l'INSERT. background : FastAPI l'exécute après l'envoi de la réponse,
    dans le même process. batch : les lignes partent dans une file, un thread les écrit par lots.
    En background et en batch, le client n'attend plus la base, mais une ligne est perdue si le
    process meurt avant l'écriture (compromis mesuré dans docs/extension.md)."""
    if STATE["log_mode"] == "batch":
        if STATE["writer"] is not None:
            STATE["writer"].submit(storage.prediction_rows(items, responses))
    elif STATE["log_mode"] == "background":
        tasks.add_task(_log, items, responses)
    else:
        _log(items, responses)


@app.post("/v1/predict", response_model=PredictionResponse, tags=["model"])
def predict(payload: PredictionRequest, tasks: BackgroundTasks) -> PredictionResponse:
    response = _predict([payload])
    _journal(tasks, [payload], response)
    return response[0]


@app.post("/v1/predict/batch", response_model=BatchPredictionResponse, tags=["model"])
def predict_batch(payload: BatchPredictionRequest, tasks: BackgroundTasks) -> BatchPredictionResponse:
    responses = _predict(payload.items)
    _journal(tasks, payload.items, responses)
    return BatchPredictionResponse(predictions=responses)
