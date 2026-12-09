"""Tests de velov.monitor : fenêtre courante, vérité terrain à H+1, MAE et décision d'alerte.

Pas d'evidently ici : il n'est pas installé en CI, et la logique testée n'en dépend pas.
"""

from __future__ import annotations

import pandas as pd
import pytest

from velov.monitor import performance, performance_alerts, select_current, with_ground_truth

T0 = pd.Timestamp("2026-12-01T08:00:00Z")


def row(station: int, hour: int, bikes: int, pred: float, created_min: int = 0, version: str = "1.0.0") -> dict:
    return {
        "station_id": station,
        "observed_at": T0 + pd.Timedelta(hours=hour),
        "created_at": T0 + pd.Timedelta(hours=hour, minutes=created_min),
        "capacity": 20,
        "bikes_available": bikes,
        "temperature": 10.0,
        "is_raining": False,
        "predicted_bikes": pred,
        "model_version": version,
    }


def test_select_current_keeps_last_prediction_and_served_version():
    df = pd.DataFrame(
        [
            row(1, 0, 10, 9.0, created_min=0),
            row(1, 0, 10, 11.0, created_min=30),  # même heure rejouée : la plus récente gagne
            row(1, 1, 12, 12.0),
            row(1, 1, 12, 5.0, version="0.9.0"),  # autre version : exclue
        ]
    )
    out = select_current(df, days=7, model_version="1.0.0")
    assert len(out) == 2
    assert out.loc[out["observed_at"] == T0, "predicted_bikes"].item() == 11.0
    assert set(out["model_version"]) == {"1.0.0"}


def test_select_current_window_ends_at_last_observation():
    df = pd.DataFrame([row(1, 0, 10, 10.0), row(1, 24 * 10, 10, 10.0)])  # 10 jours d'écart
    out = select_current(df, days=7, model_version="1.0.0")
    assert list(out["observed_at"]) == [T0 + pd.Timedelta(days=10)]


def test_ground_truth_is_next_hour_of_same_station():
    df = select_current(
        pd.DataFrame([row(1, 0, 10, 11.0), row(1, 1, 14, 13.0), row(2, 0, 3, 3.0), row(2, 1, 5, 5.0)]),
        days=7,
        model_version="1.0.0",
    )
    out = with_ground_truth(df)
    # Une seule ligne par station a sa vérité (la dernière heure attend encore la suivante).
    assert len(out) == 2
    assert out.set_index("station_id")["truth"].to_dict() == {1: 14, 2: 5}


def test_performance_compares_model_to_persistence():
    # Station 1 : vrai 14 ; modèle 13 (erreur 1), persistance 10 (erreur 4).
    df = select_current(pd.DataFrame([row(1, 0, 10, 13.0), row(1, 1, 14, 0.0)]), days=7, model_version="1.0.0")
    perf = performance(df)
    assert perf["n"] == 1
    assert perf["mae_model"] == pytest.approx(1.0)
    assert perf["mae_persistence"] == pytest.approx(4.0)
    assert perf["ratio"] == pytest.approx(0.25)


def test_performance_refuses_without_ground_truth():
    df = select_current(pd.DataFrame([row(1, 0, 10, 10.0)]), days=7, model_version="1.0.0")
    with pytest.raises(ValueError, match="vérité terrain"):
        performance(df)


def test_alerts_on_global_ratio_and_on_stations_worse_than_persistence():
    healthy = {"ratio": 0.72, "by_station": {1: {"ratio": 0.98}, 2: {"ratio": 0.9}}}
    assert performance_alerts(healthy, max_ratio=0.85, max_bad_stations=2) == []

    global_drop = {"ratio": 0.9, "by_station": {1: {"ratio": 0.9}}}
    assert len(performance_alerts(global_drop, max_ratio=0.85, max_bad_stations=2)) == 1

    segment_drop = {"ratio": 0.8, "by_station": {s: {"ratio": 1.1} for s in range(1, 4)}}
    reasons = performance_alerts(segment_drop, max_ratio=0.85, max_bad_stations=2)
    assert len(reasons) == 1 and "3 stations" in reasons[0]
