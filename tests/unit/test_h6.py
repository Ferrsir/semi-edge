"""H6 engine and runner on synthetic daily bars only (no market data)."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6
from semiedge.research import run_h6 as rr

CAL = TradingCalendar("XNYS")
SESSIONS = CAL.sessions_in_range(date(2016, 1, 4), date(2017, 12, 29))


def _frame(seed: int, n: int = len(SESSIONS), drift: float = 0.0003) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 50 * np.exp(np.cumsum(drift + 0.015 * rng.standard_normal(n)))
    open_ = close * np.exp(0.003 * rng.standard_normal(n))
    return pd.DataFrame(
        {"open": open_, "high": np.maximum(open_, close) * 1.01,
         "low": np.minimum(open_, close) * 0.99, "close": close,
         "volume": rng.uniform(1e6, 2e6, n)},
        index=pd.DatetimeIndex([pd.Timestamp(s) for s in SESSIONS[:n]]),
    )  # fmt: skip


def _bars(frames: dict[str, pd.DataFrame]) -> dict[str, h6.Bars]:
    return {s: h6.clean(f, SESSIONS)[0] for s, f in frames.items()}


def _universe(seed: int = 0) -> dict[str, pd.DataFrame]:
    frames = {s: _frame(seed + i) for i, s in enumerate(h6.U60H)}
    frames["SPY"] = _frame(999, drift=0.0004)
    return frames


def _burst(f: pd.DataFrame, i: int, size: float = 0.08) -> None:
    """A big up day with high volume on row i, carried forward."""
    f.iloc[i:, :4] *= math.exp(size)
    f.iloc[i, 0] /= math.exp(size)  # opens at yesterday's level, closes up
    f.iloc[i, 2] = min(f.iloc[i, 2], f.iloc[i, 0])
    f.iloc[i, 4] = 1e7


# ------------------------------------------------------------------ validation


def test_clean_dispositions() -> None:
    f = _frame(1)
    extra = pd.DataFrame(f.iloc[[0]].to_numpy(), columns=f.columns,
                         index=[pd.Timestamp("2016-01-09")])  # a Saturday  # fmt: skip
    dup = f.iloc[[5]]
    bad = f.copy()
    bad.iloc[10, 1] = bad.iloc[10, 2] * 0.5  # high below low
    bad.iloc[11, 4] = np.nan  # non-finite volume
    bad.iloc[12, [1, 2]] = 40.0
    bad.iloc[12, 4] = 10  # placeholder: flat, low volume
    frame = pd.concat([bad, extra, dup]).sort_index()
    bars, v = h6.clean(frame, SESSIONS)
    assert v.off_calendar == 1
    assert v.duplicate_dates == 1
    assert v.placeholder == 1
    assert v.invalid == 2
    assert np.isnan(bars.close[[5, 10, 11, 12]]).all()
    assert v.missing == 4


def test_scale_needs_61_closes_and_a_positive_value() -> None:
    c = np.exp(np.cumsum(np.r_[0.0, 0.01 * np.random.default_rng(0).standard_normal(80)]))
    s = h6.scale(c)
    assert np.isnan(s[:60]).all()
    assert np.isfinite(s[60])
    flat = np.full(80, 10.0)
    assert np.isnan(h6.scale(flat)).all()  # zero is not a scale (F-624)
    holed = c.copy()
    holed[30] = np.nan
    assert np.isnan(h6.scale(holed)[60:91]).all()


def test_full_window_return_needs_every_close() -> None:
    c = np.arange(1.0, 30.0)
    assert h6.full_window_return(c, 5)[10] == pytest.approx(math.log(c[10] / c[5]))
    c[8] = np.nan
    assert np.isnan(h6.full_window_return(c, 5)[10])


# ------------------------------------------------------------------ trigger and outcomes


def test_trigger_needs_every_condition_and_respects_the_cooldown() -> None:
    f = _frame(3, drift=0.001)
    _burst(f, 200)
    _burst(f, 202)  # within 4 sessions: suppressed
    _burst(f, 300)
    b = h6.clean(f, SESSIONS)[0]
    t = h6.triggers(b)
    assert t[200]
    assert not t[202]
    assert t[300]
    quiet = f.copy()
    quiet.iloc[300, 4] = 1e6  # no volume surge
    assert not h6.triggers(h6.clean(quiet, SESSIONS)[0])[300]


def _bars_one(n: int = 20) -> tuple[h6.Bars, h6.Bars]:
    ones = np.ones(n)
    stock = h6.Bars(ones * 10, ones * 10.5, ones * 9.5, ones * 10, ones * 1e6)
    spy = h6.Bars(ones * 100, ones * 101, ones * 99, ones * 100, ones * 1e6)
    return stock, spy


def test_status_precedence_and_r() -> None:
    stock, spy = _bars_one()
    stock.close[8] = 11.0  # exit of a 3-day hold from d=5
    st, r = h6.status_and_r(stock, spy, s_d=0.02, d=5, h=3, cost=0.001)
    assert st == "ok"
    assert r == pytest.approx((math.log(11 / 10) - 0 - 0.002) / (0.02 * math.sqrt(3)))
    stock.open[6] = np.nan
    stock.close[7] = np.nan
    assert h6.status_and_r(stock, spy, s_d=0.02, d=5, h=3, cost=0.001)[0] == "unfillable"
    stock.open[6] = 10.0
    assert h6.status_and_r(stock, spy, s_d=0.02, d=5, h=3, cost=0.001)[0] == "unscorable_stock"
    stock.close[7] = 10.0
    spy.close[8] = np.nan
    assert h6.status_and_r(stock, spy, s_d=0.02, d=5, h=3, cost=0.001)[0] == (
        "unscorable_benchmark"
    )
    assert h6.status_and_r(stock, spy, s_d=0.02, d=18, h=3, cost=0.001)[0] == "incomplete"


# ------------------------------------------------------------------ causality


def _planted() -> dict[str, pd.DataFrame]:
    frames = _universe()
    for k, sym in enumerate(h6.U60H[:10]):
        _burst(frames[sym], 150 + 20 * k)
    return frames


def test_future_poisoning_changes_no_trigger_or_feature() -> None:
    frames = _planted()
    base = h6.events(_bars(frames), SESSIONS)
    cut = 250
    rng = np.random.default_rng(4)
    poisoned = {}
    for s, f in frames.items():
        g = f.copy()
        g.iloc[cut + 1 :, :4] *= rng.uniform(0.7, 1.3, (len(g) - cut - 1, 1))
        g.iloc[cut + 1 :, 4] *= rng.uniform(0.1, 10, len(g) - cut - 1)
        poisoned[s] = g
    again = h6.events(_bars(poisoned), SESSIONS)

    def upto(ev: pd.DataFrame) -> pd.DataFrame:
        cols = ["symbol", "day", *h6.FEATURES]
        return ev.loc[ev["day"] <= cut, cols].sort_values(["symbol", "day"]).reset_index(drop=True)

    assert len(upto(base)) > 0
    pd.testing.assert_frame_equal(upto(again), upto(base))


def test_prefix_run_matches_full_run() -> None:
    frames = _planted()
    full = h6.events(_bars(frames), SESSIONS, with_outcomes=False)
    k = 300
    short = {s: f.iloc[:k] for s, f in frames.items()}
    part = h6.events({s: h6.clean(f, SESSIONS[:k])[0] for s, f in short.items()}, SESSIONS[:k],
                     with_outcomes=False)  # fmt: skip
    cols = ["symbol", "day", *h6.FEATURES]
    exp = full[full["day"] < k][cols].sort_values(["symbol", "day"]).reset_index(drop=True)
    got = part[cols].sort_values(["symbol", "day"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(got, exp)


def test_outcomes_attached_later_are_the_same() -> None:
    bars = _bars(_planted())
    bare = h6.events(bars, SESSIONS, with_outcomes=False)
    pd.testing.assert_frame_equal(h6.attach_outcomes(bars, bare), h6.events(bars, SESSIONS))


# ------------------------------------------------------------------ label boundaries and gates


def test_label_boundaries() -> None:
    """F-621: development keeps only exits by D's end; folds only exits before the test year."""
    sessions = CAL.sessions_in_range(date(2021, 12, 20), date(2023, 1, 10))
    last_d = max(i for i, s in enumerate(sessions) if s <= rr.D_END)
    view = pd.DataFrame({"session": [sessions[last_d - 2], sessions[last_d - 2]],
                         "exit_day": [last_d, last_d + 3]})  # fmt: skip
    assert len(rr.usable_for_development(view, sessions)) == 1
    first_2022 = min(i for i, s in enumerate(sessions) if s.year == 2022)
    fold = pd.DataFrame({"session": [sessions[first_2022 - 2]] * 2,
                         "exit_day": [first_2022 - 1, first_2022 + 1]})  # fmt: skip
    assert len(rr.fold_train(fold, sessions, (2021,), 2022)) == 1


def test_block_bound_is_seeded_and_exact_for_a_constant() -> None:
    sessions = CAL.sessions_in_range(date(2023, 1, 3), date(2023, 6, 30))
    acc = pd.DataFrame({"session": sessions, "R": 0.4})
    assert rr.block_lower_bound(acc, sessions) == pytest.approx(0.4)
    noisy = acc.assign(R=np.random.default_rng(2).standard_normal(len(sessions)))
    assert rr.block_lower_bound(noisy, sessions) == rr.block_lower_bound(noisy, sessions)
    assert rr.block_lower_bound(noisy, sessions) < noisy["R"].mean()


def test_w_gates() -> None:
    sessions = CAL.sessions_in_range(date(2023, 1, 3), date(2023, 12, 29))
    n = 240
    view = pd.DataFrame({"session": [sessions[i % len(sessions)] for i in range(n)],
                         "R": [0.3] * 200 + [0.0] * 40, "R_stress": [0.2] * 200 + [-0.1] * 40,
                         "status": ["ok"] * n})  # fmt: skip
    sc = np.r_[np.ones(200), np.zeros(40)]
    g = rr.w_gates(view, sc, 0.5, sessions)["gates"]
    assert g["passes"] is True
    holes = view.assign(status=["ok"] * 189 + ["unscorable_stock"] * 51)
    assert rr.w_gates(holes, np.ones(n), 0.5, sessions)["gates"]["W6"] is False


# ------------------------------------------------------------------ model path and runner checks


def _events_frame(n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    x = rng.standard_normal((n, len(h6.FEATURES)))
    ev = pd.DataFrame(x, columns=list(h6.FEATURES))
    ev["status"] = "ok"
    ev["y"] = (x[:, 0] + 0.5 * rng.standard_normal(n) > 0).astype(int)
    ev["R"] = np.where(ev["y"] == 1, 0.4, -0.4)
    ev["R_stress"] = ev["R"] - 0.1
    ev["session"] = [SESSIONS[i % len(SESSIONS)] for i in range(n)]
    ev["symbol"] = [h6.U60H[i % 60] for i in range(n)]
    return ev


def test_model_path_on_sixteen_features() -> None:
    """F-691: fit, score and importance run on H6's 16 features."""
    pytest.importorskip("sklearn")
    ev = _events_frame(1500, 1)
    ev["f9"] = np.nan  # an empty training column is left out (spec, F-629)
    m = rr.fit(ev)
    assert m.h6_empty_features_ == ["f9"]
    sc = rr.score(m, ev)
    assert sc.shape == (1500,)
    imp = rr.importance(m, ev)
    assert imp is not None
    assert set(imp) == set(h6.FEATURES)
    with pytest.raises(rr.H6FailedError, match="999 labeled"):
        rr.fit(_events_frame(999, 2))


def test_summary_counts_every_reason() -> None:
    """F-692: each failure reason, its total and the selected ones are counted."""
    ev = _events_frame(6, 3)
    ev["status"] = ["ok", "unfillable", "unscorable_stock", "unscorable_benchmark", "ok", "ok"]
    s = rr.summary(ev, np.array([1, 1, 1, 0, 0, 1.0]), 0.5)
    assert (s["unfillable"], s["unscorable_stock"], s["unscorable_benchmark"]) == (1, 1, 1)
    assert s["not_ok"] == 3
    assert s["selected_not_ok"] == 2
    assert s["accepted"] == 2


GOOD = {"model_sha256": "a" * 64, "threshold": 0.55}


@pytest.mark.parametrize(
    "holds",
    [
        {"1": GOOD},  # missing holds
        {"1": GOOD, "3": GOOD, "5": {**GOOD, "threshold": 0.01}},  # off the grid
        {"1": GOOD, "3": GOOD, "5": {"model_sha256": "short", "threshold": 0.5}},
        {"1": {"failed": "x"}, "3": {"failed": "y"}, "5": {"failed": "z"}},  # none alive
        {"1": GOOD, "3": GOOD, "5": {**GOOD, "extra": 1}},
    ],
)
def test_malformed_freeze_holds_are_refused(holds: dict[str, object]) -> None:
    """F-694."""
    with pytest.raises(rr.H6FailedError):
        rr.check_holds(holds)


def test_freeze_must_match_the_development_report() -> None:
    holds = {"1": GOOD, "3": {"failed": "no threshold"}, "5": GOOD}
    rr.check_holds(holds)
    dev = {"holds": {"1": GOOD, "3": {"failed": "no threshold"}, "5": {**GOOD, "threshold": 0.6}}}
    with pytest.raises(rr.H6FailedError, match="hold 5: freeze differs"):
        rr.check_holds(holds, dev)


def test_engine_identity_covers_the_h5_schema() -> None:
    """F-695: h5.py is part of the frozen engine."""
    assert "src/semiedge/research/h5.py" in rr.ENGINE_PATHS


def _write_file(tmp_path: Path, frame: pd.DataFrame, sym: str = "MMM") -> Path:
    path = rr._path(tmp_path, sym)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = frame.assign(source="alpaca", feed="sip", adjustment="split",
                       fetched_at=pd.Timestamp("2026-11-30", tz="UTC"))  # fmt: skip
    out.index.name = "session"
    out.to_parquet(path)
    return path


def test_loader_applies_duplicate_disposition_and_d_only_read(tmp_path: Path) -> None:
    """F-696, F-697: duplicates reach the frozen disposition; ``until`` decodes D rows only."""
    f = _frame(5)
    with_dup = pd.concat([f, f.iloc[[5]]]).sort_index()
    _write_file(tmp_path, with_dup)
    raw = rr.read_raw(tmp_path, "MMM")
    bars, v = h6.clean(raw, SESSIONS)
    assert v.duplicate_dates == 1
    assert np.isnan(bars.close[5])
    early = rr.read_raw(tmp_path, "MMM", until=date(2016, 6, 30))
    assert pd.DatetimeIndex(early.index).max() <= pd.Timestamp("2016-06-30")
    bad = f.assign()
    _write_file(tmp_path, bad, "EMR")
    p = rr._path(tmp_path, "EMR")
    t = pd.read_parquet(p)
    t["source"] = "fixture"
    t.to_parquet(p)
    with pytest.raises(rr.H6FailedError, match="not Alpaca SIP"):
        rr.read_raw(tmp_path, "EMR")


def test_w_gates_report_every_gate_value() -> None:
    """F-693: W3 baseline, W4 stress mean and W5 remaining mean are reported."""
    sessions = CAL.sessions_in_range(date(2023, 1, 3), date(2023, 12, 29))
    view = pd.DataFrame({"session": sessions[:120], "R": 0.2, "R_stress": 0.1, "status": "ok"})
    out = rr.w_gates(view, np.ones(120), 0.5, sessions)
    assert out["W3_baseline_mean_R"] == pytest.approx(0.2)
    assert out["W4_stress_mean_R"] == pytest.approx(0.1)
    assert out["W5_remaining_mean_R"] == pytest.approx(0.2)


def test_failed_holds_are_reconciled_too() -> None:
    """F-699: a surviving hold relabelled as failed, or a changed reason, is refused."""
    dev = {"holds": {"1": GOOD, "3": {"failed": "no threshold"}, "5": GOOD}}
    relabelled = {"1": GOOD, "3": {"failed": "no threshold"}, "5": {"failed": "x"}}
    with pytest.raises(rr.H6FailedError, match="hold 5"):
        rr.check_holds(relabelled, dev)
    reason = {"1": GOOD, "3": {"failed": "other reason"}, "5": GOOD}
    with pytest.raises(rr.H6FailedError, match="hold 3"):
        rr.check_holds(reason, dev)
    rr.check_holds({"1": GOOD, "3": {"failed": "no threshold"}, "5": GOOD}, dev)


@pytest.mark.parametrize("bad", ["not-a-timestamp", None])
def test_fetch_times_must_be_valid(tmp_path: Path, bad: object) -> None:
    """F-700: null or naive/non-timestamp fetch times are refused."""
    _write_file(tmp_path, _frame(6))
    p = rr._path(tmp_path, "MMM")
    t = pd.read_parquet(p)
    t["fetched_at"] = bad
    t.to_parquet(p)
    with pytest.raises(rr.H6FailedError, match="fetch times"):
        rr.read_raw(tmp_path, "MMM")


# ------------------------------------------------------------------ H6b (every stock-day, top 3)

from semiedge.research import run_h6b as rb  # noqa: E402


def test_every_stock_day_mode_is_causal_and_eligible_only() -> None:
    frames = _planted()
    bars = _bars(frames)
    ev = h6.events(bars, SESSIONS, with_outcomes=False, every_stock_day=True)
    s = h6.scale(bars["MMM"].close)
    days = set(ev.loc[ev["symbol"] == "MMM", "day"])
    expected = {d for d in range(1, len(SESSIONS)) if np.isfinite(s[d]) and np.isfinite(s[d - 1])}
    assert days == expected
    cut = 250
    rng = np.random.default_rng(7)
    poisoned = {}
    for sym, f in frames.items():
        g = f.copy()
        g.iloc[cut + 1 :, :4] *= rng.uniform(0.7, 1.3, (len(g) - cut - 1, 1))
        poisoned[sym] = g
    again = h6.events(_bars(poisoned), SESSIONS, with_outcomes=False, every_stock_day=True)
    cols = ["symbol", "day", *h6.FEATURES]

    def upto(e: pd.DataFrame) -> pd.DataFrame:
        return e.loc[e["day"] <= cut, cols].sort_values(["symbol", "day"]).reset_index(drop=True)

    pd.testing.assert_frame_equal(upto(again), upto(ev))


def test_select_top_ties_and_short_days() -> None:
    d1, d2 = date(2023, 1, 3), date(2023, 1, 4)
    view = pd.DataFrame({"session": [d1] * 5 + [d2] * 2,
                         "symbol": ["E", "D", "C", "B", "A", "X", "Y"]})  # fmt: skip
    sc = np.array([0.9, 0.5, 0.5, 0.5, 0.1, 0.2, 0.3])
    mask = rb.select_top(view, sc)
    chosen = set(view.loc[mask, "symbol"])
    assert chosen == {"E", "B", "C", "X", "Y"}  # 0.9 then the 0.5 tie by symbol: B, C; day 2 has 2


def test_development_gate() -> None:
    view = pd.DataFrame({"status": ["ok"] * 6, "R": [0.5, 0.4, -0.2, -0.3, -0.1, 0.0]})
    assert rb.development_gate(view, np.array([1, 1, 0, 0, 0, 0], dtype=bool))
    assert not rb.development_gate(view, np.array([0, 0, 1, 1, 0, 0], dtype=bool))
    low = view.assign(R=[0.01, 0.01, 0.5, 0.5, 0.5, 0.5])
    assert not rb.development_gate(low, np.array([1, 1, 0, 0, 0, 0], dtype=bool))  # below all


GOOD_B = {"model_sha256": "b" * 64}


@pytest.mark.parametrize(
    "holds",
    [
        {"1": GOOD_B},
        {"1": GOOD_B, "3": GOOD_B, "5": {**GOOD_B, "threshold": 0.5}},
        {"1": {"failed": "a"}, "3": {"failed": "b"}, "5": {"failed": "c"}},
    ],
)
def test_h6b_malformed_freeze_holds(holds: dict[str, object]) -> None:
    with pytest.raises(rb.H6bFailedError):
        rb.check_holds(holds)


def test_h6b_freeze_reconciles_every_hold() -> None:
    dev = {"holds": {"1": GOOD_B, "3": {"failed": "gate"}, "5": GOOD_B}}
    rb.check_holds({"1": GOOD_B, "3": {"failed": "gate"}, "5": GOOD_B}, dev)
    with pytest.raises(rb.H6bFailedError, match="hold 5"):
        rb.check_holds({"1": GOOD_B, "3": {"failed": "gate"}, "5": {"failed": "x"}}, dev)


def test_x_gates_values() -> None:
    sessions = CAL.sessions_in_range(date(2023, 1, 3), date(2024, 6, 28))
    n = len(sessions) * 3
    view = pd.DataFrame({"session": [sessions[i // 3] for i in range(n)], "R": 0.3,
                         "R_stress": 0.2, "status": "ok"})  # fmt: skip
    sel = np.zeros(n, dtype=bool)
    sel[::3] = True
    view.loc[~sel, "R"] = 0.0
    out = rb.x_gates(view, sel, sessions)
    assert out["gates"]["passes"] is True
    assert out["X3_baseline_mean_R"] == pytest.approx(0.1)
    assert rb.x_gates(view, np.zeros(n, dtype=bool), sessions)["gates"]["X1"] is False


def test_h6b_engine_identity() -> None:
    assert "src/semiedge/research/run_h6b.py" in rb.ENGINE_PATHS
    assert "src/semiedge/research/h6.py" in rb.ENGINE_PATHS


def test_every_stock_day_prefix_run_matches_full_run() -> None:
    """F-804: a run cut at session k gives the same eligible rows and features up to k."""
    frames = _planted()
    full = h6.events(_bars(frames), SESSIONS, with_outcomes=False, every_stock_day=True)
    k = 300
    part = h6.events({s: h6.clean(f.iloc[:k], SESSIONS[:k])[0] for s, f in frames.items()},
                     SESSIONS[:k], with_outcomes=False, every_stock_day=True)  # fmt: skip
    cols = ["symbol", "day", *h6.FEATURES]
    exp = full[full["day"] < k][cols].sort_values(["symbol", "day"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(
        part[cols].sort_values(["symbol", "day"]).reset_index(drop=True), exp
    )


def test_outcomes_only_for_requested_holds() -> None:
    """F-802: failed holds never reach outcome evaluation."""
    bars = _bars(_planted())
    bare = h6.events(bars, SESSIONS, with_outcomes=False)
    out = h6.attach_outcomes(bars, bare, holds=(3,))
    assert "status_3" in out.columns
    assert "status_1" not in out.columns
    assert "status_5" not in out.columns


def test_h6b_test_rebuilds_from_d_only_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """F-804: after the freeze checks, the first bars read are D-only (until 2022-12-30)."""
    import hashlib
    import json

    dev_dir = tmp_path / "dev"
    dev_dir.mkdir()
    holds = {"1": {"failed": "gate"}, "3": GOOD_B, "5": {"failed": "gate"}}
    (dev_dir / "h6b_develop.json").write_text(json.dumps({"holds": holds}), encoding="utf-8")
    dev_sha = hashlib.sha256((dev_dir / "h6b_develop.json").read_bytes()).hexdigest()
    fr = {"holds": holds, "develop_report_sha256": dev_sha, "data_sha256": {"x": "y"}}
    monkeypatch.setattr(rb, "check_freeze", lambda: fr)
    monkeypatch.setattr(rb, "check_inputs", lambda d: None)
    monkeypatch.setattr(rb, "data_hashes", lambda d: {"x": "y"})
    calls: list[object] = []

    class StopError(Exception):
        pass

    def fake_load(data_dir: Path, sessions: list[date], *, until: date | None = None) -> None:
        calls.append(until)
        raise StopError

    monkeypatch.setattr(rb, "load", fake_load)
    with pytest.raises(StopError):
        rb.test(tmp_path, dev_dir, {})
    assert calls == [rb.D_END]


def test_freeze_needs_the_developing_engine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """F-801: a development report from another engine commit cannot be frozen."""
    import json
    import subprocess

    dev_dir = tmp_path / "dev"
    dev_dir.mkdir()
    import hashlib

    (dev_dir / "h6b_model_h3.pkl").write_bytes(b"model")
    sha = hashlib.sha256(b"model").hexdigest()
    (dev_dir / "h6b_develop.json").write_text(json.dumps({
        "engine_commit": "0" * 40, "data_sha256": {},
        "holds": {"1": {"failed": "a"}, "3": {"model_sha256": sha}, "5": {"failed": "c"}},
    }), encoding="utf-8")  # fmt: skip

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, stdout="" if args[0] == "status" else "f" * 40)

    monkeypatch.setattr(rb, "_git", git)
    with pytest.raises(rb.H6bFailedError, match="different engine commit"):
        rb.freeze(dev_dir)
