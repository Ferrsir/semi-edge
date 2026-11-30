"""H5 runner: model settings, threshold rule and V gates on synthetic numbers only."""

from __future__ import annotations

import hashlib
import json
import pickle
from datetime import date, timedelta
from pathlib import Path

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


def test_v5_ranks_zero_event_sessions_too() -> None:
    """F-566: with fewer than five positive sessions, zero-sum sessions are removed first."""
    start = date(2023, 1, 3)
    sessions = [start + timedelta(days=i) for i in range(20)]
    # two positive sessions, many negative ones, and sessions with no accepted event at all
    rs = [1.0, 1.0] + [-0.1] * 10
    days = [sessions[0], sessions[1]] + [sessions[2 + i % 5] for i in range(10)]
    out = rh.v_gates(_v(rs, days), np.ones(len(rs)), 0.5, sessions)
    removed = [date.fromisoformat(d) for d in out["top5_sessions_removed"]]
    assert removed[:2] == [sessions[0], sessions[1]]
    assert all(d not in days[2:] for d in removed[2:])  # zero-event sessions, not losers
    assert out["mean_R_without_top5"] == pytest.approx(-0.1)


def test_empty_v_reports_failure_not_a_crash() -> None:
    """F-565: no events at all fails V1 and V6 cleanly."""
    empty = _v([], [])
    g = rh.v_gates(empty, np.empty(0), 0.5, [date(2023, 1, 3)])["gates"]
    assert g["V1"] is False
    assert g["passes"] is False
    assert rh.score(object(), empty.assign(**{f: [] for f in h5.FEATURES})).shape == (0,)


def test_freeze_mismatch_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """F-561: the V test stops when the committed freeze does not match the files in use."""
    frozen = tmp_path / "h5-freeze.json"
    frozen.write_text(json.dumps({
        "spec_sha256": "0" * 64, "uv_lock_sha256": "0" * 64, "features": list(h5.FEATURES),
        "d_validation_report_sha256": "0" * 64, "threshold": 0.55, "engine_commit": "0" * 40,
        "develop_report_sha256": "0" * 64, "model_sha256": "0" * 64,
    }), encoding="utf-8")  # fmt: skip
    monkeypatch.setattr(rh, "FREEZE", frozen)
    monkeypatch.setattr(rh, "committed", lambda path: None)
    with pytest.raises(rh.H5FailedError, match=r"freeze does not match: spec, uv\.lock"):
        rh.check_freeze()


def test_cache_with_bars_outside_its_block_is_refused(tmp_path: Path) -> None:
    """F-562: a V cache holding a D bar (or a changed file) is not read."""
    base = tmp_path / "raw" / "bars" / "1min" / "feed=sip" / "adjustment=split"
    base.mkdir(parents=True)
    expected = {}
    for s in rh.SYMBOLS:
        idx = pd.DatetimeIndex([pd.Timestamp("2022-12-30 15:00", tz="UTC")], name="timestamp")
        pd.DataFrame({"close": [1.0]}, index=idx).to_parquet(base / f"{s}.parquet")
        expected[s] = hashlib.sha256((base / f"{s}.parquet").read_bytes()).hexdigest()[:16]
    with pytest.raises(rh.H5FailedError, match="outside its block"):
        rh.check_cache(tmp_path, expected, rh.V_START, rh.V_END)
    expected["NVDA"] = "0" * 16
    with pytest.raises(rh.H5FailedError, match="NVDA: input"):
        rh.check_cache(tmp_path, expected, rh.V_START, rh.V_END)


def _matching_freeze(tmp_path: Path, engine_commit: str) -> Path:
    frozen = tmp_path / "h5-freeze.json"
    frozen.write_text(json.dumps({
        "spec_sha256": rh._sha(rh.SPEC), "uv_lock_sha256": rh._sha(rh.LOCK),
        "features": list(h5.FEATURES), "d_validation_report_sha256": rh._sha(rh.D_VALIDATION),
        "threshold": 0.55, "engine_commit": engine_commit,
        "develop_report_sha256": "0" * 64, "model_sha256": "0" * 64,
    }), encoding="utf-8")  # fmt: skip
    return frozen


def test_changed_engine_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """F-567: a freeze whose engine commit differs from the code in use stops the V test."""
    monkeypatch.setattr(rh, "FREEZE", _matching_freeze(tmp_path, "0" * 40))
    monkeypatch.setattr(rh, "committed", lambda path: None)
    with pytest.raises(rh.H5FailedError, match="engine code differs"):
        rh.check_freeze()


def test_validate_v_reads_nothing_without_a_freeze(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """F-568: the freeze check runs before any V bar is loaded."""
    calls: list[object] = []

    def no_freeze() -> None:
        raise rh.H5FailedError("no freeze")

    monkeypatch.setattr(rh, "check_freeze", no_freeze)
    monkeypatch.setattr(rh, "load_minute_frames", lambda *a, **k: calls.append(a))
    monkeypatch.setattr("sys.argv", ["run_h5", "validate-v", "--v-data-dir", str(tmp_path)])
    with pytest.raises(rh.H5FailedError, match="no freeze"):
        rh.main()
    assert calls == []


def test_report_digest_is_the_file_digest(tmp_path: Path) -> None:
    """F-570: the printed hash is the hash of the bytes on disk (no newline translation)."""
    path = tmp_path / "r.json"
    digest = rh._write(path, {"a": [1, 2], "b": "x"})
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert b"\r\n" not in path.read_bytes()


def test_input_errors_still_write_a_failure_report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """F-571: a missing development report becomes a written FAILED report."""
    monkeypatch.setattr(rh, "check_freeze", lambda: {"develop_report_sha256": "0" * 64})
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", [
        "run_h5", "test", "--data-dir", str(tmp_path), "--v-data-dir", str(tmp_path),
        "--develop", str(tmp_path / "missing"), "--output", str(out),
    ])  # fmt: skip
    rh.main()
    report = json.loads((out / "h5_test.json").read_text(encoding="utf-8"))
    assert report["verdict"].startswith("FAILED: input error reading")
    assert "FileNotFoundError" in report["verdict"]


@pytest.mark.parametrize("bad", [{"threshold": None}, {"features": "f1"}, [], {"model_sha256": 1}])
def test_malformed_freeze_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad: object
) -> None:
    """F-572: a malformed freeze record fails cleanly, and the run still writes its report."""
    good = json.loads(_matching_freeze(tmp_path, "0" * 40).read_text(encoding="utf-8"))
    record = {**good, **bad} if isinstance(bad, dict) else bad
    frozen = tmp_path / "bad.json"
    frozen.write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setattr(rh, "FREEZE", frozen)
    monkeypatch.setattr(rh, "committed", lambda path: None)
    with pytest.raises(rh.H5FailedError, match="malformed"):
        rh.check_freeze()
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", [
        "run_h5", "test", "--data-dir", str(tmp_path), "--v-data-dir", str(tmp_path),
        "--develop", str(tmp_path), "--output", str(out),
    ])  # fmt: skip
    rh.main()
    assert "malformed" in json.loads((out / "h5_test.json").read_text(encoding="utf-8"))["verdict"]


def test_feature_with_no_value_in_training_is_left_out() -> None:
    """Spec change log: an all-NaN training column is passed as 0, so no split can use it."""
    ev = _events(3000, np.random.default_rng(8))
    ev["f14"] = np.nan
    m = rh.fit(ev)
    assert m.h5_empty_features_ == ["f14"]
    nodes = [pred[0].nodes for pred in m._predictors]
    assert not any((n["feature_idx"][n["is_leaf"] == 0] == 13).any() for n in nodes)
    later = ev.copy()
    later["f14"] = 5.0  # prediction inputs are unchanged and carry no weight
    np.testing.assert_allclose(rh.score(m, later), rh.score(m, ev))


def test_a_defect_is_recorded_as_error_not_as_a_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(rh, "develop", broken)
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["run_h5", "develop", "--data-dir", str(tmp_path),
                                     "--output", str(out)])  # fmt: skip
    with pytest.raises(RuntimeError, match="boom"):
        rh.main()
    verdict = json.loads((out / "h5_develop.json").read_text(encoding="utf-8"))["verdict"]
    assert verdict.startswith("ERROR (not a result): RuntimeError")


def test_malformed_json_freeze_is_a_failed_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """F-602: bad JSON at the input boundary is FAILED, not a defect."""
    frozen = tmp_path / "f.json"
    frozen.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(rh, "FREEZE", frozen)
    monkeypatch.setattr(rh, "committed", lambda path: None)
    with pytest.raises(rh.H5FailedError, match=r"input error reading .*JSONDecodeError"):
        rh.check_freeze()


def test_corrupt_parquet_is_a_failed_input(tmp_path: Path) -> None:
    """F-602: an invalid Parquet file in a cache is FAILED at the read boundary."""
    base = tmp_path / "raw" / "bars" / "1min" / "feed=sip" / "adjustment=split"
    base.mkdir(parents=True)
    expected = {}
    for s in rh.SYMBOLS:
        (base / f"{s}.parquet").write_bytes(b"not parquet")
        expected[s] = hashlib.sha256(b"not parquet").hexdigest()[:16]
    with pytest.raises(rh.H5FailedError, match="input error reading"):
        rh.check_cache(tmp_path, expected, rh.V_START, rh.V_END)


@pytest.mark.parametrize("exc", [KeyError("internal"), TypeError("bad call"), ValueError("x")])
def test_unexpected_errors_are_defects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, exc: Exception
) -> None:
    """F-601: KeyError, TypeError or ValueError outside an input boundary is ERROR, re-raised."""

    def broken(*args: object) -> None:
        raise exc

    monkeypatch.setattr(rh, "develop", broken)
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["run_h5", "develop", "--data-dir", str(tmp_path),
                                     "--output", str(out)])  # fmt: skip
    with pytest.raises(type(exc)):
        rh.main()
    verdict = json.loads((out / "h5_develop.json").read_text(encoding="utf-8"))["verdict"]
    assert verdict.startswith("ERROR (not a result)")


def test_fit_leaves_inputs_and_partly_filled_columns_alone() -> None:
    """F-604: only columns with no finite value are replaced; the caller's frame is unchanged."""
    ev = _events(3000, np.random.default_rng(11))
    ev["f14"] = np.where(np.arange(3000) % 2 == 0, np.inf, np.nan)  # non-finite only: empty
    ev["f15"] = np.where(np.arange(3000) < 10, 1.0, np.nan)  # partly finite: kept as is
    before = ev.copy()
    m = rh.fit(ev)
    assert m.h5_empty_features_ == ["f14"]
    pd.testing.assert_frame_equal(ev, before)


def test_rebuild_hash_with_an_empty_feature_is_stable() -> None:
    ev = _events(3000, np.random.default_rng(12))
    ev["f14"] = np.nan
    a = hashlib.sha256(pickle.dumps(rh.fit(ev))).hexdigest()
    b = hashlib.sha256(pickle.dumps(rh.fit(ev.copy()))).hexdigest()
    assert a == b


@pytest.mark.parametrize("exc", [OSError("disk"), ValueError("bad parquet")])
def test_provenance_read_errors_are_failed_inputs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, exc: Exception
) -> None:
    """F-605: the provenance read is an input boundary too."""

    def unreadable(*args: object, **kwargs: object) -> None:
        raise exc

    monkeypatch.setattr(rh, "load_minute_frames", unreadable)
    with pytest.raises(rh.H5FailedError, match="input error reading"):
        rh.input_provenance([tmp_path])
