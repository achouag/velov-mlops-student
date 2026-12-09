"""Contrôle de traçabilité de l'extension (EX-08) : N prédictions réussies doivent laisser N lignes en base.

Envoie N requêtes /v1/predict en parallèle et attend toutes les réponses. Locust ne convient pas ici :
à l'arrêt, il coupe les requêtes en vol sans les compter, alors que le serveur les a déjà traitées et
journalisées ; le nombre de lignes dépasse alors le nombre de succès comptés.

    python loadtest/trace_check.py http://127.0.0.1:8001 --n 500

Affiche le nombre de réponses 200 ; loadtest/journalisation.sh le compare aux lignes ajoutées en base.
"""

from __future__ import annotations

import argparse
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx


def payload(i: int) -> dict:
    capacity = 20
    instant = datetime.now(UTC) - timedelta(minutes=i)
    return {
        "station_id": i % 20 + 1,
        "timestamp": instant.replace(second=0, microsecond=0).isoformat(),
        "capacity": capacity,
        "bikes_available": random.randint(0, capacity),
        "temperature": 12.0,
        "is_raining": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compte les prédictions réussies sur N requêtes.")
    parser.add_argument("url", help="adresse de l'API, ex. http://127.0.0.1:8001")
    parser.add_argument("--n", type=int, default=500)
    parser.add_argument("--workers", type=int, default=10, help="requêtes simultanées")
    args = parser.parse_args()

    with httpx.Client(base_url=args.url, timeout=10) as client, ThreadPoolExecutor(args.workers) as pool:
        codes = list(pool.map(lambda i: client.post("/v1/predict", json=payload(i)).status_code, range(args.n)))
    print(sum(code == 200 for code in codes))


if __name__ == "__main__":
    main()
