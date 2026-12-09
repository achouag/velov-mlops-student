"""Tests de l'écriture par lots (LOG_MODE=batch, extension niveau 2)."""

from __future__ import annotations

from prometheus_client import REGISTRY

from velov.api import storage


def test_batch_writer_groups_rows_and_flushes_on_stop(monkeypatch):
    batches: list[int] = []
    monkeypatch.setattr(storage, "write_rows", lambda engine, rows: batches.append(len(rows)))
    writer = storage.BatchWriter(engine=None, max_rows=200, max_wait=0.05)
    writer.submit([{"n": i} for i in range(250)])  # déposées avant le démarrage du thread
    writer.start()
    writer.stop()
    assert batches == [200, 50]  # deux INSERT au lieu de 250 transactions


def test_batch_writer_counts_dropped_rows_instead_of_blocking():
    before = REGISTRY.get_sample_value("velov_journal_dropped_total") or 0.0
    writer = storage.BatchWriter(engine=None, maxsize=1)  # thread non démarré : la file reste pleine
    writer.submit([{"n": 1}, {"n": 2}, {"n": 3}])
    assert REGISTRY.get_sample_value("velov_journal_dropped_total") - before == 2


def test_batch_writer_survives_a_database_error(monkeypatch):
    calls: list[int] = []

    def failing_write(engine, rows):
        calls.append(len(rows))
        raise RuntimeError("base indisponible")

    monkeypatch.setattr(storage, "write_rows", failing_write)
    writer = storage.BatchWriter(engine=None, max_wait=0.05)
    writer.start()
    writer.submit([{"n": 1}])
    writer.stop()  # ne lève pas : l'erreur est journalisée, le thread s'arrête proprement
    assert calls == [1]
