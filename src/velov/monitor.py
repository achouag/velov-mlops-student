"""Surveillance du modèle servi : dérive des entrées et erreur réelle (S6, TP6 étape 4).

Ce que fait le module, dans cet ordre :
    1. Référence : la semaine qui précède la semaine rejouée, prise dans la fenêtre de test du modèle
       servi (jamais vue à l'entraînement), avec les prédictions du modèle sur cette semaine.
    2. Courant : les N derniers jours de la table predictions, une ligne par station et par heure
       (la dernière prédiction gagne si une heure a été rejouée deux fois).
    3. Dérive : Evidently compare les distributions colonne par colonne, rapport dans reports/drift.html.
    4. Performance : la vérité terrain d'une prédiction faite à t est la disponibilité observée à t + 1 h,
       qui arrive avec l'appel de l'heure suivante. MAE du modèle face à la persistance, globale et
       par station. Code de sortie 1 si l'alerte de performance sonne.

La dérive seule ne déclenche pas d'alerte : la température dérive chaque semaine (saisonnalité) sans
dégrader l'erreur. C'est l'erreur réelle, comparée à la persistance (EX-05), qui décide.

Usage :
    python -m velov.monitor --db "$DATABASE_URL" --data data/velov_history.csv --out reports/
    python -m velov.monitor --db sqlite:///data/predictions.db --data data/velov_history.csv
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import create_engine

from velov.features import FEATURES, add_features
from velov.train import load_table

# Colonnes surveillées pour la dérive : entrées utiles au modèle et sortie du modèle.
DRIFT_COLUMNS = ["temperature", "bikes_available", "occupancy_rate", "predicted_bikes", "is_raining"]
NUMERIC_DRIFT = ["temperature", "bikes_available", "occupancy_rate", "predicted_bikes"]
CATEGORICAL_DRIFT = ["is_raining"]


def reference_window(raw: pd.DataFrame, days: int) -> pd.DataFrame:
    """Les `days` jours qui précèdent les `days` derniers jours des données.

    replay.py rejoue les `days` derniers jours : la référence est la période juste avant. Les deux sont
    dans la fenêtre de test (14 jours par défaut) : aucune n'a servi à l'entraînement.
    """
    ts = pd.to_datetime(raw["timestamp"], utc=True)
    end = ts.max() - pd.Timedelta(days=days)
    start = end - pd.Timedelta(days=days)
    return raw.assign(timestamp=ts)[(ts > start) & (ts <= end)].copy()


def predict_reference(reference: pd.DataFrame, model) -> pd.DataFrame:
    """Prédictions du modèle servi sur la référence, bornées comme dans l'API (0 à capacity)."""
    features = add_features(reference)
    preds = np.clip(model.predict(features[FEATURES]), 0, reference["capacity"].to_numpy())
    out = reference.copy()
    out["predicted_bikes"] = np.round(preds, 2)
    out["occupancy_rate"] = out["bikes_available"] / out["capacity"]
    out["observed_at"] = out["timestamp"]
    return out


def load_current(db_url: str, days: int, model_version: str) -> pd.DataFrame:
    """Les `days` derniers jours de predictions pour la version servie, une ligne par station et heure."""
    engine = create_engine(db_url)
    df = pd.read_sql_table("predictions", engine)
    engine.dispose()
    return select_current(df, days, model_version)


def select_current(predictions: pd.DataFrame, days: int, model_version: str) -> pd.DataFrame:
    """Filtre la table predictions : version du modèle, fenêtre, dédoublonnage (la plus récente gagne).

    La fenêtre finit à la dernière observation en base, pas à maintenant : replay.py décale les données
    d'un nombre entier de semaines, la semaine rejouée peut donc finir jusqu'à 7 jours avant aujourd'hui.
    """
    df = predictions.copy()
    df["observed_at"] = pd.to_datetime(df["observed_at"], utc=True)
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True)
    df = df[df["model_version"] == model_version]
    if df.empty:
        return df
    df = df[df["observed_at"] > df["observed_at"].max() - pd.Timedelta(days=days)]
    df = df.sort_values("created_at").drop_duplicates(["station_id", "observed_at"], keep="last")
    df["occupancy_rate"] = df["bikes_available"] / df["capacity"]
    df["is_raining"] = df["is_raining"].astype(int)
    return df.sort_values(["station_id", "observed_at"]).reset_index(drop=True)


def with_ground_truth(current: pd.DataFrame) -> pd.DataFrame:
    """Ajoute truth : vélos observés à t + 1 h pour la même station. Les lignes sans vérité sont retirées."""
    truth = current[["station_id", "observed_at", "bikes_available"]].rename(columns={"bikes_available": "truth"})
    truth["observed_at"] = truth["observed_at"] - pd.Timedelta(hours=1)
    return current.merge(truth, on=["station_id", "observed_at"], how="inner")


def performance(current: pd.DataFrame) -> dict:
    """MAE du modèle et de la persistance (dans 1 h, autant de vélos que maintenant), globale et par station."""
    df = with_ground_truth(current)
    if df.empty:
        raise ValueError("Aucune prédiction avec vérité terrain : rejouer au moins deux heures consécutives")
    df["err_model"] = (df["predicted_bikes"] - df["truth"]).abs()
    df["err_persistence"] = (df["bikes_available"] - df["truth"]).abs()
    by_station = df.groupby("station_id")[["err_model", "err_persistence"]].mean()
    by_station["ratio"] = by_station["err_model"] / by_station["err_persistence"]
    mae_model, mae_persistence = df["err_model"].mean(), df["err_persistence"].mean()
    return {
        "n": int(len(df)),
        "mae_model": round(float(mae_model), 3),
        "mae_persistence": round(float(mae_persistence), 3),
        "ratio": round(float(mae_model / mae_persistence), 3),
        "by_station": {
            int(sid): {k: round(float(v), 3) for k, v in row.items()}
            for sid, row in by_station.sort_values("ratio", ascending=False).iterrows()
        },
    }


def performance_alerts(perf: dict, max_ratio: float, max_bad_stations: int) -> list[str]:
    """Raisons d'alerte. Vide si tout va bien.

    - global : le modèle ne bat plus assez la persistance (ratio au-dessus de max_ratio) ;
    - segment : plus de max_bad_stations stations où le modèle fait pire que la persistance (ratio > 1),
      un décrochage local que la moyenne globale peut masquer.
    """
    reasons = []
    if perf["ratio"] > max_ratio:
        reasons.append(f"ratio global {perf['ratio']:.2f} au-dessus du seuil {max_ratio:.2f}")
    bad = [sid for sid, s in perf["by_station"].items() if s["ratio"] > 1]
    if len(bad) > max_bad_stations:
        reasons.append(f"{len(bad)} stations pires que la persistance (seuil {max_bad_stations}) : {bad}")
    return reasons


def drift_scores(reference: pd.DataFrame, current: pd.DataFrame, html_path: Path) -> dict:
    """Score de dérive par colonne (Evidently), et rapport HTML.

    Import local : evidently n'est ni dans l'image de l'API ni dans la CI (requirements-monitoring.txt).
    """
    from evidently import DataDefinition, Dataset, Report
    from evidently.presets import DataDriftPreset

    definition = DataDefinition(numerical_columns=NUMERIC_DRIFT, categorical_columns=CATEGORICAL_DRIFT)
    ref = Dataset.from_pandas(reference[DRIFT_COLUMNS].astype({"is_raining": int}), data_definition=definition)
    cur = Dataset.from_pandas(current[DRIFT_COLUMNS], data_definition=definition)
    snapshot = Report([DataDriftPreset()]).run(current_data=cur, reference_data=ref)
    html_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot.save_html(str(html_path))

    scores = {}
    for metric in snapshot.dict()["metrics"]:
        config = metric.get("config", {})
        column = config.get("column")
        if column in DRIFT_COLUMNS:
            scores[column] = {
                "score": round(float(metric["value"]), 3),
                "method": config.get("method"),
                "threshold": config.get("threshold"),
            }
    return scores


def format_report(version: str, n_ref: int, n_cur: int, drift: dict, perf: dict, alerts: list[str]) -> str:
    lines = [f"Modèle {version} · référence {n_ref} · courant {n_cur}", "", "Dérive (score par colonne)"]
    for col, d in drift.items():
        flag = "  dérive" if d["threshold"] is not None and d["score"] > d["threshold"] else ""
        lines.append(f"  {col:<16} {d['score']:.3f}   ({d['method']}, seuil {d['threshold']}){flag}")
    lines += [
        "",
        f"Performance sur {perf['n']} prédictions",
        f"  MAE modèle       {perf['mae_model']:.3f}",
        f"  MAE persistance  {perf['mae_persistence']:.3f}  (ratio {perf['ratio']:.2f})",
        "  Stations les plus mal prédites (ratio modèle / persistance) :",
    ]
    for sid, s in list(perf["by_station"].items())[:5]:
        lines.append(
            f"    station {sid:>2}  MAE {s['err_model']:.3f}  "
            f"persistance {s['err_persistence']:.3f}  ratio {s['ratio']:.2f}"
        )
    lines.append("")
    lines += [f"ALERTE : {r}" for r in alerts] or ["Pas d'alerte de performance"]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Dérive et erreur réelle du modèle servi.")
    parser.add_argument("--db", required=True, help="URL SQLAlchemy de la base des prédictions")
    parser.add_argument("--data", type=Path, help="données d'entraînement du modèle servi (défaut : data.path)")
    parser.add_argument("--model-dir", type=Path, default=Path("models"))
    parser.add_argument("--out", type=Path, default=Path("reports"))
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--max-ratio", type=float, default=0.85, help="seuil du ratio MAE modèle / persistance")
    parser.add_argument("--max-bad-stations", type=int, default=2, help="stations tolérées pires que la persistance")
    args = parser.parse_args()

    from velov.api.main import load_model  # même chargement vérifié (empreinte SHA-256) que l'API

    model, metadata = load_model(args.model_dir)
    data_path = args.data or Path(metadata["data"]["path"])
    version = metadata["model_version"]
    if str(data_path) != metadata["data"]["path"]:
        # Sinon on mesure l'écart entre deux jeux de données, pas une dérive.
        print(f"Attention : le modèle a été entraîné sur {metadata['data']['path']}, pas sur {data_path}")

    reference = predict_reference(reference_window(load_table(data_path), args.days), model)
    current = load_current(args.db, args.days, version)
    if current.empty:
        sys.exit(f"Aucune prédiction du modèle {version} sur les {args.days} derniers jours : lancer velov.replay")

    drift = drift_scores(reference, current, args.out / "drift.html")
    perf = performance(current)
    alerts = performance_alerts(perf, args.max_ratio, args.max_bad_stations)

    print(format_report(version, len(reference), len(current), drift, perf, alerts))
    payload = {
        "model_version": version,
        "n_reference": len(reference),
        "n_current": len(current),
        "drift": drift,
        "performance": perf,
        "alerts": alerts,
    }
    (args.out / "monitor.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    sys.exit(1 if alerts else 0)


if __name__ == "__main__":
    main()
