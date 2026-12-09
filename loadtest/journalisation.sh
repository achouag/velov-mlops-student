#!/usr/bin/env bash
# Extension « coût de la journalisation » (docs/extension.md) : même image, quatre configurations,
# même protocole (loadtest/paliers.sh).
#   A : sans DATABASE_URL, aucune écriture (plancher)
#   B : écriture synchrone avant la réponse (LOG_MODE=sync, le comportement d'origine)
#   C : écriture après l'envoi de la réponse (LOG_MODE=background)
#   D : file et écriture par lots dans un thread (LOG_MODE=batch, niveau 2)
#
# Prérequis : la stack du compose lancée (base comprise), .env présent, image velov-api construite.
#   ./loadtest/journalisation.sh
#   python loadtest/summary.py results/journalisation_B --markdown
#
# L'API de mesure remplace le service api du compose sur son réseau (alias api) : elle joint la base
# comme le service normal et Prometheus la lit. Bornée à 1 cœur, comme le worker unique de la VM.
# Variables : CONFIGS (défaut "A B C D"), PALIERS, DUREE, WARMUP (transmises à paliers.sh),
# RUN pour une répétition sans écraser la précédente (résultats dans results/journalisation_<RUN>_<config>).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

NET="${COMPOSE_PROJECT_NAME:-$(basename "$PWD")}_default"
IMAGE="velov-api:${TAG:-dev}"
PORT=8001
DB_URL="postgresql+psycopg://velov:${POSTGRES_PASSWORD}@db:5432/velov"
CONFIGS="${CONFIGS:-A B C D}"
export PALIERS="${PALIERS:-10 25 50 100}" DUREE="${DUREE:-1m}" WARMUP="${WARMUP:-30s}"

count_rows() { docker compose exec -T db psql -U velov -tAc "SELECT count(*) FROM predictions"; }

# Contrôle de traçabilité : N prédictions réussies doivent laisser N lignes en base (EX-08).
trace_check() {
  local out="$1" before after ok
  before=$(count_rows)
  ok=$(python loadtest/trace_check.py "http://127.0.0.1:$PORT" --n 500)
  sleep 2  # en background et en batch (lots toutes les 0,2 s), les dernières écritures suivent les réponses
  after=$(count_rows)
  echo "predictions_reussies=$ok lignes_ajoutees=$((after - before))" | tee "$out/trace.txt"
}

docker compose stop api
trap 'docker stop velov-mesure > /dev/null 2>&1 || true; docker compose start api' EXIT
for cfg in $CONFIGS; do
  case "$cfg" in
    A) env=(-e LOG_MODE=sync) ;;
    B) env=(-e DATABASE_URL="$DB_URL" -e LOG_MODE=sync) ;;
    C) env=(-e DATABASE_URL="$DB_URL" -e LOG_MODE=background) ;;
    D) env=(-e DATABASE_URL="$DB_URL" -e LOG_MODE=batch) ;;
    *) echo "Configuration inconnue : $cfg (A, B, C ou D)" >&2; exit 1 ;;
  esac
  echo "=== Configuration $cfg"
  docker run -d --rm --name velov-mesure --network "$NET" --network-alias api --cpus 1 \
    -p "127.0.0.1:$PORT:8000" -e MODEL_DIR=/app/models "${env[@]}" "$IMAGE" > /dev/null
  until curl -fs "localhost:$PORT/ready" > /dev/null; do sleep 1; done
  prefix="journalisation_${RUN:+${RUN}_}$cfg"
  ./loadtest/paliers.sh "http://127.0.0.1:$PORT" "$prefix"
  [ "$cfg" != A ] && trace_check "results/$prefix"
  docker stop velov-mesure > /dev/null
  while docker ps -a --format '{{.Names}}' | grep -qx velov-mesure; do sleep 1; done
done
