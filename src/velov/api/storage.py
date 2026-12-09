"""Journalisation des prédictions en base (introduite en S2 avec docker compose).

Pourquoi journaliser ? Sans trace des entrées et sorties, impossible de mesurer
la performance réelle quand la vérité terrain arrive (H+1), ni de détecter une
dérive des données (S6). PostgreSQL dans le compose, SQLite dans les tests.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import UTC, datetime

from prometheus_client import Counter
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Engine,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    insert,
)

logger = logging.getLogger("velov.api.storage")

# velov_journal_dropped_total : lignes abandonnées parce que la file du mode batch était pleine.
# Une perte de traçabilité ne doit jamais être silencieuse (EX-08).
JOURNAL_DROPPED = Counter("velov_journal_dropped", "Lignes de journal abandonnées, file d'écriture pleine")

metadata = MetaData()

predictions = Table(
    "predictions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("station_id", Integer, nullable=False),
    Column("observed_at", DateTime(timezone=True), nullable=False),  # UTC, comme tout le système
    Column("capacity", Integer, nullable=False),
    Column("bikes_available", Integer, nullable=False),
    Column("temperature", Float, nullable=False),
    Column("is_raining", Boolean, nullable=False),
    Column("predicted_bikes", Float, nullable=False),
    Column("model_version", String(32), nullable=False),
)


def init(database_url: str) -> Engine:
    engine = create_engine(database_url, pool_pre_ping=True)
    metadata.create_all(engine)  # S2 : suffisant. En production : migrations (Alembic).
    return engine


def log_predictions(engine: Engine, items, responses) -> None:
    write_rows(engine, prediction_rows(items, responses))


def write_rows(engine: Engine, rows: list[dict]) -> None:
    """Une transaction pour toutes les lignes : SQLAlchemy en fait un seul INSERT multi-lignes."""
    with engine.begin() as conn:
        conn.execute(insert(predictions), rows)


def prediction_rows(items, responses) -> list[dict]:
    now = datetime.now(UTC)
    return [
        {
            "created_at": now,
            "station_id": item.station_id,
            "observed_at": item.timestamp,
            "capacity": item.capacity,
            "bikes_available": item.bikes_available,
            "temperature": item.temperature,
            "is_raining": item.is_raining,
            "predicted_bikes": resp.predicted_bikes,
            "model_version": resp.model_version,
        }
        for item, resp in zip(items, responses, strict=True)
    ]


class BatchWriter:
    """Écriture par lots depuis un thread dédié (LOG_MODE=batch, extension niveau 2).

    La requête dépose ses lignes dans une file et repart. Le thread vide la file par lots : un INSERT
    dès que max_rows lignes attendent, ou au plus tard toutes les max_wait secondes. Le coût fixe d'une
    transaction (connexion, BEGIN, COMMIT) est payé une fois par lot au lieu d'une fois par prédiction.

    Compromis, écrits dans l'ADR-0004 :
    - une ligne arrive en base jusqu'à max_wait après la réponse (le monitoring travaille à l'heure) ;
    - les lignes encore en file sont perdues si le process est tué ; un arrêt propre (stop) les écrit ;
    - file pleine : la ligne est abandonnée et comptée (velov_journal_dropped_total), la prédiction
      n'attend jamais la base.
    """

    def __init__(self, engine: Engine, max_rows: int = 200, max_wait: float = 0.2, maxsize: int = 10_000):
        self.engine = engine
        self.max_rows = max_rows
        self.max_wait = max_wait
        self.queue: queue.Queue[dict] = queue.Queue(maxsize=maxsize)
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._run, name="velov-journal", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def submit(self, rows: list[dict]) -> None:
        for row in rows:
            try:
                self.queue.put_nowait(row)
            except queue.Full:
                JOURNAL_DROPPED.inc()

    def stop(self) -> None:
        """Arrêt propre : le thread écrit ce qui reste dans la file, puis s'arrête."""
        self._stopping.set()
        self._thread.join()

    def _run(self) -> None:
        while not (self._stopping.is_set() and self.queue.empty()):
            batch = self._next_batch()
            if not batch:
                continue
            try:
                write_rows(self.engine, batch)
            except Exception:
                # Comme en mode synchrone : une erreur de base ne fait jamais tomber l'API.
                logger.exception("Échec de l'écriture d'un lot de %d prédictions", len(batch))

    def _next_batch(self) -> list[dict]:
        """Jusqu'à max_rows lignes, en attendant au plus max_wait secondes."""
        batch: list[dict] = []
        deadline = time.monotonic() + self.max_wait
        while len(batch) < self.max_rows:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                batch.append(self.queue.get(timeout=remaining))
            except queue.Empty:
                break
        return batch
