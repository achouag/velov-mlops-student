# velov-mlops

Projet fil rouge du cours **Industrialisation de l'IA dans le Cloud** (M2 Data Engineering / IA).

Objectif métier : prédire, pour chaque station Vélo'v, le nombre de vélos disponibles **dans une heure**,
et servir cette prédiction via une API fiable, conteneurisée, puis déployée (on-premise et cloud).

## Progression par session

Chaque étape du cours correspond à un tag git. Absent ou bloqué : repartez du tag de fin de la session précédente.

| Tag | Contenu |
|---|---|
| `s1-start` | Données simulées, features, entraînement. API à compléter (TP1) |
| `s1-end` | Modèle v0 servi par FastAPI, tests pytest |
| `s2-end` | Image Docker multi-stage, compose API + PostgreSQL, journalisation des prédictions |
| `s3-end` | Pipeline : collecte bronze, dbt silver et gold sur DuckDB, contrat Pandera, flow Prefect |
| `s4-end` | Suivi MLflow, registre (alias champion / challenger), promotion, export, CI GitHub Actions |
| `s5-end` | Test de charge Locust, décomposition de la latence, export ONNX vérifié, quantization de DistilBERT |

```bash
git checkout s1-end          # récupérer l'état de fin de S1
git checkout -b mon-binome   # travailler sur sa propre branche
```

## Démarrage rapide

Prérequis : Python 3.11+ (3.12 recommandé), git, Docker Desktop ou Docker Engine.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows : .venv\Scripts\activate
pip install -r requirements-dev.txt
pip install -e .                     # rend le package velov importable

python -m velov.data                 # génère data/velov_history.csv (simulateur, seed fixe)
python -m velov.train                # entraîne et écrit models/model.joblib + models/metadata.json
python -m velov.train --mlflow       # idem + run tracé dans MLflow (voir « MLflow (S4) »)
pytest                               # tests
uvicorn velov.api.main:app --reload  # API sur http://127.0.0.1:8000/docs (--reload : en dev uniquement)
```

Exemple d'appel :

```bash
curl -X POST http://127.0.0.1:8000/v1/predict \
  -H "Content-Type: application/json" \
  -d '{"station_id": 3, "timestamp": "2026-10-06T08:00:00+02:00", "capacity": 20,
       "bikes_available": 12, "temperature": 14.5, "is_raining": false}'
```

Le `timestamp` doit porter un fuseau (`+02:00`, `Z`...) : sans fuseau, l'API répond 422.
Les instants sont renvoyés et journalisés en UTC (`"target_timestamp": "2026-10-06T07:00:00Z"`).

## Exigences du projet

Le service doit respecter les exigences de [docs/exigences.md](docs/exigences.md), de S1 à S9.
Chaque rendu indique celles qu'il couvre et comment le vérifier.

## Docker (S2)

```bash
python -m velov.data && python -m velov.train   # l'image embarque models/ : il doit exister
docker build -t velov-api:0.1.0 .
docker run --rm -p 8000:8000 velov-api:0.1.0

cp .env.example .env                            # puis changer POSTGRES_PASSWORD
docker compose up --build -d
docker compose logs -f api
docker compose down                             # -v pour supprimer aussi le volume Postgres
```

## Pipeline de données (S3)

```bash
python -m velov.ingest --replay data/fixtures     # bronze de démonstration (48 h, 20 stations)
python -m velov.ingest                            # ou un instantané du vrai flux de la Métropole
cd velov_dbt && dbt build --profiles-dir . && cd ..   # silver et gold, tests et contrat
python -m velov.contract                          # contrat Pandera sur la table gold
python -m velov.train --data data/velov.duckdb --test-days 1
python -m velov.flow                              # les trois étapes orchestrées par Prefect
```

dbt est le seul écrivain de `data/velov.duckdb` : le reste ouvre la base en lecture seule.
Collecte continue sur la VM : voir l'en-tête de `src/velov/ingest.py` (crontab, toutes les 5 minutes).

## MLflow (S4)

```bash
# même PostgreSQL que l'API (service db), base dédiée "mlflow" ; aucun nouveau secret
docker compose -f compose.yaml -f compose.mlflow.yaml up -d --build  # http://<ip-vm>:5000
export MLFLOW_TRACKING_URI=http://127.0.0.1:5000    # sans serveur : sqlite:///mlflow.db

python -m velov.train --version 0.1.0 --register    # run tracé + version "challenger"
python -m velov.promote                             # décision, sans rien changer
python -m velov.promote --apply                     # déplace l'alias "champion" si la règle est remplie
python -m velov.export --alias champion --out models/
./scripts/release.sh                                # sur la VM : export, build, redémarrage de l'API
```

La règle de promotion et la livraison du modèle sont justifiées dans `src/velov/promote.py`
et `docs/adr/0002-livraison-du-modele.md`. La CI est dans `.github/workflows/ci.yml`.

## Serving sous charge et optimisation (S5)

```bash
# depuis le POSTE, vers l'API sur la VM (jamais depuis la machine qui sert l'API)
pip install -r requirements-loadtest.txt
./loadtest/paliers.sh http://<ip-vm>:8000 w1      # échauffement, puis 10, 25, 50, 100, 150 usagers
python loadtest/summary.py results/w1 --markdown  # p50, p95, p99, débit, erreurs, capacité sous le SLO

# où passe le temps d'une prédiction (sans réseau)
python scripts/bench_predict.py --n 500 --batch 1 100 1000

# même modèle en ONNX : export refusé si une prédiction s'écarte de plus de 0,001 vélo
pip install -r requirements-optim.txt
python -m velov.export_onnx
MODEL_FORMAT=onnx uvicorn velov.api.main:app --host 0.0.0.0 --port 8000

# TP5a, en local : DistilBERT float32 contre int8 (taille, latence, précision sur SST-2)
python scripts/bench_quantization.py
```

SLO, capacité mesurée et critères de retour arrière : `docs/runbook.md` (EX-16, EX-18).
Choix du moteur d'inférence et son triplet mesuré : `docs/adr/0003-moteur-inference.md` (EX-17).

## Exploitation et monitoring (S6)

Fournis pour le TP6 : `compose.monitoring.yaml` (proxy Nginx en HTTPS, Prometheus, Grafana),
`docker/nginx/`, `docker/prometheus/`, `docker/grafana/provisioning/`, `scripts/make_cert.sh`,
`src/velov/replay.py` et `requirements-monitoring.txt`. À écrire : l'instrumentation de l'API,
les règles d'alerte, le tableau de bord et `src/velov/monitor.py`.

```bash
# sur la VM : certificat pour son adresse, puis la stack complète
./scripts/make_cert.sh 192.168.1.2xx
# dans .env : GRAFANA_ADMIN_PASSWORD=... et COMPOSE_FILE=compose.yaml:compose.mlflow.yaml:compose.monitoring.yaml
docker compose up -d

# depuis le poste : l'API n'est joignable qu'en HTTPS, avec le certificat de la VM
curl -s --cacert certs/velov.crt https://192.168.1.2xx/ready

# rejouer une semaine d'observations contre l'API (scénarios : normal, froid, demenagement)
pip install -r requirements-monitoring.txt
python -m velov.replay --url https://192.168.1.2xx --cacert certs/velov.crt --scenario normal
```

### Rendu TP6 du binôme (télétravail, sans VM)

Sans accès à la VM, toute la stack tourne sur le poste (Docker Desktop), `<hôte>` = `127.0.0.1`,
certificat créé par `./scripts/make_cert.sh 127.0.0.1`. Ce qui est vérifié, avec la commande qui le prouve :

| Livrable | Preuve | Résultat |
|---|---|---|
| API instrumentée (`main.py`) | `pytest tests/test_api.py` ; `curl -s localhost:8000/metrics \| grep velov_model_info` | test vert ; `velov_model_info{format="joblib",model_version="0.1.0"} 1.0` |
| Seau `le="0.2"` pour `/v1/predict` | même `curl`, `grep 'le="0.2"'` | présent |
| Règles d'alerte (`alerts.yml`) | `promtool check rules` puis `promtool test rules alerts_test.yml` (image `prom/prometheus:v3.13.5`) | `SUCCESS: 4 rules found` puis `SUCCESS` |
| `velov.monitor` | `velov.replay` (normal, froid, demenagement) contre uvicorn + SQLite, puis `python -m velov.monitor --db sqlite:///data/predictions.db` | codes de sortie 0, 0, 1 ; chiffres en model card, section 8 |
| Étape 1 : HTTPS par le proxy | les appels du runbook, section 3 | `301`, code curl `60`, `200`, `404`, `502` ; port 8000 fermé (code curl `7`) ; `certs/` ignoré par git |
| Étape 2 : Prometheus lit l'API | `curl -s localhost:9090/api/v1/targets` | `velov-api` up |
| `ApiInjoignable` en vrai | `docker compose stop api`, puis page Alerts | pending après 25 s, firing après 97 s |
| `LatenceHorsSLO` en vrai | palier de 100 usagers (extension) | SLI tombé à 0,66, alerte firing |
| Étape 3 : tableau provisionné | `docker compose rm -sf grafana && docker volume rm velov_grafanadata && docker compose up -d grafana` | « Vélo'v API » revient dans le dossier Velov, 4 panneaux |
| Étape 4 sur PostgreSQL | `velov.replay` via `https://127.0.0.1`, puis `velov.monitor --db postgresql+psycopg://...@127.0.0.1:5432/velov` | mêmes chiffres qu'en SQLite (ratio 0,72) |
| Extension niveau 2 : coût de la journalisation | `./loadtest/journalisation.sh` (A, B, C, D) puis `python loadtest/summary.py results/journalisation_D --markdown` | tableau et lecture dans [docs/extension.md](docs/extension.md) ; décision dans l'ADR-0004 |
| Tests | `pytest` | 51 passés, 1 ignoré |

Commandes du test local de l'étape 4 :

```bash
DATABASE_URL=sqlite:///data/predictions.db uvicorn velov.api.main:app --port 8010
python -m velov.replay --url http://127.0.0.1:8010 --scenario normal
python -m velov.monitor --db sqlite:///data/predictions.db --out reports/normal
```

Extension : [docs/extension.md](docs/extension.md). Point projet : [docs/point_projet.md](docs/point_projet.md).
Usage de l'IA : [docs/usage_ia.md](docs/usage_ia.md).

## Structure

```
src/velov/
  data.py          simulateur de données (remplacé par l'open data en S3, même schéma)
  features.py      features partagées entraînement / API (anti training-serving skew)
  ingest.py        collecte du flux GBFS vers data/bronze, idempotente (S3)
  contract.py      contrat Pandera de la table d'entraînement (S3)
  flow.py          flow Prefect : ingestion, dbt, contrat (S3)
  train.py         entraînement, baseline, paquet model.joblib + metadata.json
  export_onnx.py   export ONNX vérifié ligne à ligne, servi avec MODEL_FORMAT=onnx (S5)
  tracking.py      run MLflow, registre, alias (S4)
  promote.py       règle de promotion challenger / champion (S4)
  export.py        version du registre -> models/ avant le build (S4)
  retrain.py       réentraînement : entraîner, enregistrer, décider (S4)
  api/main.py      FastAPI : /health, /ready, /v1/model, /v1/predict, /v1/predict/batch, /metrics ; LOG_MODE sync, background ou batch
  api/schemas.py   contrat d'entrée / sortie (Pydantic)
  api/storage.py   journalisation des prédictions (S2) ; écriture par lots, BatchWriter (extension)
  replay.py        rejoue une semaine d'observations contre l'API (S6)
  monitor.py       dérive Evidently et MAE réelle face à la persistance, code de sortie 1 si alerte (S6)
tests/             pytest (features, API, ingestion, contrat, qualité du modèle, registre, ONNX)
loadtest/          test de charge Locust, paliers, résumé (S5)
scripts/           benchmarks de latence et de quantization (S5), release, fixtures
.github/workflows/ CI : lint, tests, scan de secrets, build et /ready de l'image (S4)
docs/              templates : model card, runbook, ADR
velov_dbt/         projet dbt : silver (stg_*), gold (station_hourly), tests, contrat (S3)
data/fixtures/     bronze de démonstration, régénérable avec scripts/make_fixtures.py (S3)
exercices/         démo pickle (S1), audit, debug et conformité Docker (S2), audit SQL (S3), audit d'un test de charge (S5)
```

## Usage de l'IA générative

Chaque activité indique son mode : **sans IA**, **IA déclarée** ou **IA imposée**.
En mode IA déclarée, ajoutez dans la description de vos commits ou de votre rendu :
outil utilisé, ce que vous lui avez demandé, ce que vous avez vérifié ou corrigé.
