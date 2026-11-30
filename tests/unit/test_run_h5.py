"""H5 runner: model settings, threshold rule and V gates on synthetic numbers only."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from semiedge.research import h5
from semiedge.research import run_h5 as rh

pytest.importorskip("sklearn")


def test_model_settings_are_the_spec_settings() -> None:
    p = rh.model().get_params()
    expected = {
        "loss": "log_loss", "learning_rate": 0.05, "max_iter": 200, "max_leaf_nodes": 15,
        "max_depth": None, "min_samples_leaf": 200, "l2_regularization": 1.0,
        "max_features": 1.0, "max_bins": 255, "categorical_features": None,
        "monotonic_cst": None, "interaction_cst": None, "warm_start": False,
        "early_stopping": False, "class_weight": None, "random_state": 20261130,
    }  # fmt: skip
    assert {k: p[k] for k in expected} == expected


def _events(n: int, rng: np.random.Generator, y: np.ndarray | None = None) -> pd.DataFrame:
    x = rng.standard_normal((n, len(h5.FEATURES)))
    frame = pd.DataFrame(x, columns=list(h5.FEATURES))
    frame["status"] = "ok"
    frame["y"] = y if y is not None else (x[:, 0] > 0).astype(int)
    frame["R"] = np.where(frame["y"] == 1, 0.5, -0.5)
    frame["R_stress"] = frame["R"] - 0.1
    return frame


def test_fit_refuses_small_or_single_class_sets() -> None:
    rng = np.random.default_rng(0)
    with pytest.raises(rh.H5FailedError, match="999 labeled"):
        rh.fit(_events(999, rng))
    with pytest.raises(rh.H5FailedError, match="1 class"):
        rh.fit(_events(1500, rng, y=np.ones(1500, dtype=int)))
    assert rh.fit(_events(1500, rng)) is not None


def _pooled(**means: tuple[int, float]) -> dict[float, dict[str, object]]:
    out: dict[float, dict[str, object]] = {}
    for t in rh.THRESHOLDS:
        acc, mean = means.get(f"t{int(t * 100)}", (0, -1.0))
        out[t] = {"accepted": acc, "mean_R": mean}
    return out


def test_threshold_rule() -> None:
    assert rh.choose_threshold(_pooled(t50=(1000, 0.01), t55=(600, 0.05), t60=(299, 0.9))) == 0.55
    assert rh.choose_threshold(_pooled(t50=(1000, 0.05), t55=(600, 0.05))) == 0.50  # tie: lower
    assert rh.choose_threshold(_pooled(t50=(1000, -0.01), t55=(600, -0.02))) is None
    assert rh.choose_threshold(_pooled(t60=(299, 0.9))) is None


def _v(rs: list[float], days: list[date], status: list[str] | None = None) -> pd.DataFrame:
    return pd.DataFrame({"R": rs, "R_stress": [r - 0.05 for r in rs], "session": days,
                         "status": status or ["ok"] * len(rs)})  # fmt: skip


def test_v_gates_pass_and_fail() -> None:
    start = date(2023, 1, 3)
    sessions = [start + timedelta(days=i) for i in range(60)]
    days = [sessions[i % 60] for i in range(240)]
    ev = _v([0.3] * 240, days)
    sc = np.r_[np.ones(200), np.zeros(40)]  # 200 selected, 40 not
    ev.loc[200:, "R"] = 0.0  # the unselected events are worse, so V3 holds
    g = rh.v_gates(ev, sc, 0.5, sessions)["gates"]
    assert g == {"V1": True, "V2": True, "V3": True, "V4": True, "V5": True, "V6": True,
                 "passes": True}  # fmt: skip
    few = rh.v_gates(ev, np.r_[np.ones(99), np.zeros(141)], 0.5, sessions)["gates"]
    assert few["V1"] is False
    lucky = _v([5.0] * 5 + [-0.1] * 195, [sessions[i] for i in range(5)] +
               [sessions[5 + i % 55] for i in range(195)])  # fmt: skip
    assert rh.v_gates(lucky, np.ones(200), 0.5, sessions)["gates"]["V5"] is False
    holes = _v([0.3] * 200, days[:200], ["ok"] * 189 + ["unscorable"] * 11)
    assert rh.v_gates(holes, np.ones(200), 0.5, sessions)["gates"]["V6"] is False


def test_lower_bound_counts_zero_event_sessions_and_is_seeded() -> None:
    start = date(2023, 1, 3)
    sessions = [start + timedelta(days=i) for i in range(30)]
    acc = _v([1.0, -0.5, 0.2] * 10, [sessions[i] for i in range(10)] * 3)
    a, b = rh.lower_bound(acc, sessions), rh.lower_bound(acc, sessions)
    assert a == b
    assert a < acc["R"].mean()
    same = _v([0.4] * 30, sessions[:30])
    assert rh.lower_bound(same, sessions) == pytest.approx(0.4)


def test_refit_is_byte_identical() -> None:
    """The V run rebuilds the frozen model from D and compares hashes, so fitting is exact."""
    import hashlib
    import pickle

    ev = _events(3000, np.random.default_rng(5))
    a = hashlib.sha256(pickle.dumps(rh.fit(ev))).hexdigest()
    b = hashlib.sha256(pickle.dumps(rh.fit(ev.copy()))).hexdigest()
    assert a == b
