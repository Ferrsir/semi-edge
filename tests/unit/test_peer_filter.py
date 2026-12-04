"""Synthetic feature leakage, chronological purge and model controls only."""

from __future__ import annotations

import importlib.util
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from test_peer_earnings_engine import INDEX, SESSIONS, bars, candidate, missing

from semiedge.research import peer_filter as f


@pytest.fixture(autouse=True)
def isolated_optional_dependency_for_sample_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    if importlib.util.find_spec("sklearn") is None:
        # Numerical fit controls skip without the optional group; sample gates remain testable.
        monkeypatch.setattr(f, "_environment", lambda: (None, {"synthetic": "only"}))


START = datetime(2026, 1, 1, tzinfo=ZoneInfo("America/New_York"))


def decision(i: int, value: float, *, evaluation: bool = False) -> f.Decision:
    clock = (
        START + timedelta(days=5)
        if evaluation
        else datetime(2023, 1, 2, tzinfo=UTC) + timedelta(days=i % 600)
    )
    return f.Decision(
        event_id=("eval" if evaluation else "train") + str(i),
        strategy="peer_earnings_v1",
        decision_at=clock,
        information_start=clock - timedelta(days=30),
        features_available_at=clock,
        values=(value, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
    )


def training(n: int = 1200, *, shuffled: bool = False) -> list[f.Labelled]:
    rng = np.random.default_rng(20261203)
    result = []
    for i in range(n):
        positive = i % 2 == 0
        row = decision(i, 1.0 if positive else -1.0)
        label = bool(rng.integers(0, 2)) if shuffled else positive
        result.append(
            f.Labelled(
                row, row.decision_at + timedelta(days=7), row.decision_at + timedelta(days=8), label
            )
        )
    return result


def test_feature_vector_ignores_future_outcomes_and_missing_future_bars() -> None:
    b = bars()
    obs = candidate().observation
    initial = f.features(obs, b, SESSIONS)
    assert len(initial) == 8
    assert initial[0] == 1.0
    assert initial[1] > 0
    assert initial[2] == 0
    for symbol in b:
        missing(b[symbol], INDEX + 1)
    assert f.features(obs, b, SESSIONS) == initial


def test_missing_feature_is_common_population_rejection() -> None:
    b = bars()
    missing(b["SPY"], INDEX - 20)
    with pytest.raises(ValueError, match="missing or invalid"):
        f.features(candidate().observation, b, SESSIONS)


def test_short_or_gapped_feature_history_and_unknown_pair_fail_closed() -> None:
    with pytest.raises(ValueError, match="21 complete"):
        f.features(candidate().observation, bars(), SESSIONS[INDEX - 5 :])
    sessions = SESSIONS.copy()
    del sessions[INDEX - 10]
    with pytest.raises(ValueError, match="contiguous"):
        f.features(candidate().observation, bars(), sessions)
    with pytest.raises(ValueError, match="not eligible"):
        f.features(candidate(peer="MU").observation, bars(), SESSIONS)


def test_sparse_training_abstains_instead_of_lowering_minima() -> None:
    result = f.fit_predict(training(999), [decision(0, 1.0, evaluation=True)], START)
    assert result["reason"] == "insufficient_training_evidence"
    assert result["training_rows"] == 999
    assert result["predictions"] == [
        {
            "event_id": "eval0",
            "probability": None,
            "accept": False,
            "abstained": True,
        }
    ]


def test_future_label_and_20_session_embargo_are_excluded() -> None:
    rows = training(999)
    future = training(1)[0]
    future = replace(
        future,
        decision=replace(future.decision, event_id="future_label"),
        label_available_at=START + timedelta(days=1),
    )
    near = decision(7000, 1.0)
    near = replace(near, decision_at=START - timedelta(days=2))
    rows.extend(
        [future, f.Labelled(near, START + timedelta(days=1), START + timedelta(days=2), True)]
    )
    result = f.fit_predict(rows, [decision(0, 1.0, evaluation=True)], START)
    assert result["training_rows"] == 999
    assert result["excluded_training_rows"] == 2
    assert "future_label" not in result["training_ids"]
    assert result["reason"] == "insufficient_training_evidence"


def test_exact_embargo_boundary_and_old_training_rows_are_excluded() -> None:
    _, cutoff, _ = f._boundaries(START)
    row = training(1)[0]
    boundary = replace(row, label_available_at=cutoff)
    old_decision = replace(
        row.decision,
        event_id="old",
        decision_at=datetime(2022, 1, 1, tzinfo=UTC),
        information_start=datetime(2021, 12, 1, tzinfo=UTC),
        features_available_at=datetime(2022, 1, 1, tzinfo=UTC),
    )
    old = f.Labelled(
        old_decision, datetime(2022, 1, 2, tzinfo=UTC), datetime(2022, 1, 3, tzinfo=UTC), True
    )
    result = f.fit_predict([boundary, old], [decision(0, 1.0, evaluation=True)], START)
    assert result["training_rows"] == 0


def test_planted_signal_and_shuffled_label_controls() -> None:
    pytest.importorskip("sklearn")
    candidates = [decision(0, 1.0, evaluation=True), decision(1, -1.0, evaluation=True)]
    planted = f.fit_predict(training(), candidates, START)
    assert planted["reason"] is None
    assert planted["predictions"][0]["probability"] > 0.9
    assert planted["predictions"][1]["probability"] < 0.1
    null = f.fit_predict(training(shuffled=True), candidates, START)
    assert null["reason"] is None
    assert all(abs(r["probability"] - 0.5) < 0.1 for r in null["predictions"])


def test_prediction_batch_cannot_change_training_scaling_or_earlier_predictions() -> None:
    pytest.importorskip("sklearn")
    target = decision(0, 1.0, evaluation=True)
    first = f.fit_predict(training(), [target], START)
    extreme = decision(1, 1e6, evaluation=True)
    second = f.fit_predict(training(), [target, extreme], START)
    assert first["predictions"][0] == second["predictions"][0]


def test_runtime_version_mismatch_abstains_before_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    sklearn = pytest.importorskip("sklearn")
    monkeypatch.setattr(sklearn, "__version__", "unfrozen-test-version")
    result = f.fit_predict(training(), [decision(0, 1.0, evaluation=True)], START)
    assert result["reason"] == "research_dependency_version_mismatch"
    assert result["predictions"][0]["abstained"]


def test_version_failure_is_not_masked_by_small_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    sklearn = pytest.importorskip("sklearn")
    monkeypatch.setattr(sklearn, "__version__", "unfrozen-test-version")
    result = f.fit_predict(training(10), [decision(0, 1.0, evaluation=True)], START)
    assert result["reason"] == "research_dependency_version_mismatch"
    assert result["environment_failure"]


def test_missing_feature_population_is_counted_once_for_every_arm() -> None:
    b = bars()
    missing(b["SPY"], INDEX)
    result = f.feature_population([candidate().observation], b, SESSIONS)
    assert result["vectors"] == {}
    assert result["counts"] == {"missing_or_invalid_feature": 1}
    assert len(result["exclusions"]) == 1


def test_training_row_order_does_not_change_fit() -> None:
    pytest.importorskip("sklearn")
    rows = training()
    candidates = [decision(0, 1.0, evaluation=True)]
    first = f.fit_predict(rows, candidates, START)
    second = f.fit_predict(list(reversed(rows)), candidates, START)
    assert first["training_ids"] == second["training_ids"]
    assert first["predictions"] == second["predictions"]


@pytest.mark.parametrize("bad", ["clock", "features", "identity", "label", "duplicate", "quarter"])
def test_bad_inputs_fail_closed(bad: str) -> None:
    row = decision(0, 1.0)
    actions = {
        "clock": lambda: replace(row, decision_at=row.decision_at.replace(tzinfo=None)),
        "features": lambda: replace(row, values=(float("nan"),) * 8),
        "identity": lambda: replace(row, strategy="revised_pead_is_causal"),
        "label": lambda: f.Labelled(row, row.decision_at, row.decision_at, True),
        "duplicate": lambda: f.fit_predict(training(1) * 2, [], START),
        "quarter": lambda: f.fit_predict([], [], START + timedelta(days=1)),
    }
    with pytest.raises(ValueError, match=r"clock|feature|identity|label|duplicate|quarter"):
        actions[bad]()
