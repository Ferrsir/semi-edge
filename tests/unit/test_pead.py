"""pead_v1 engine on synthetic daily bars and events only (no market data)."""

from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6, pead
from semiedge.research.earnings_history import TEST_END, TEST_START, Event

CAL = TradingCalendar("XNYS")
SESSIONS = CAL.sessions_in_range(date(2022, 12, 1), TEST_END)
IDX = {s: i for i, s in enumerate(SESSIONS)}
SYM = h6.U60H[0]


def _bars(seed: int = 0) -> dict[str, h6.Bars]:
    rng = np.random.default_rng(seed)
    n = len(SESSIONS)
    out = {}
    for sym in (SYM, h6.U60H[1], h6.BENCH):
        close = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal(n)))
        open_ = close * np.exp(0.002 * rng.standard_normal(n))
        out[sym] = h6.Bars(open_, np.maximum(open_, close) * 1.01, np.minimum(open_, close) * 0.99,
                           close, np.full(n, 1e6))  # fmt: skip
    return out


def _ev(a: date, surprise: float = 0.1, sym: str = SYM) -> Event:
    return Event(sym, f"F{a}", a, a, surprise)


A = date(2024, 5, 2)


def _set_reaction(bars: dict[str, h6.Bars], a: date, stock_move: float, spy_move: float) -> None:
    i = IDX[a]
    bars[SYM].close[i] = bars[SYM].close[i - 1] * math.exp(stock_move)
    bars[h6.BENCH].close[i] = bars[h6.BENCH].close[i - 1] * math.exp(spy_move)


def test_reaction_signal_and_exact_return() -> None:
    bars = _bars()
    _set_reaction(bars, A, 0.05, 0.01)
    ev, nr = pead.score([_ev(A)], bars, SESSIONS)
    row = ev.iloc[0]
    assert nr == 0
    assert row["ear"] == pytest.approx(0.04)
    assert bool(row["signal"]) is True
    i = IDX[A]
    s, m = bars[SYM], bars[h6.BENCH]
    own = math.log(s.close[i + 20] / s.open[i + 1])
    mkt = math.log(m.close[i + 20] / m.open[i + 1])
    assert row["status"] == "ok"
    assert row["r"] == pytest.approx(own - mkt - 0.002)
    assert row["r_stress"] == pytest.approx(own - mkt - 0.004)
    assert row["price_return"] == pytest.approx(own - 0.002)
    _set_reaction(bars, A, 0.01, 0.02)  # the stock lagged SPY: no signal
    assert bool(pead.score([_ev(A)], bars, SESSIONS)[0].iloc[0]["signal"]) is False
    _set_reaction(bars, A, 0.05, 0.01)
    assert bool(pead.score([_ev(A, surprise=0.0)], bars, SESSIONS)[0].iloc[0]["signal"]) is False


def test_no_reaction_when_either_reaction_bar_is_missing() -> None:
    for sym, j in ((SYM, -1), (SYM, 0), (h6.BENCH, -1), (h6.BENCH, 0)):
        bars = _bars()
        bars[sym].close[IDX[A] + j] = np.nan
        ev, nr = pead.score([_ev(A)], bars, SESSIONS)
        assert (len(ev), nr) == (0, 1), (sym, j)


def test_status_incomplete_and_unscorable_keep_signal_membership() -> None:
    bars = _bars()
    late = SESSIONS[-20]  # a + 20 would be after the last session
    _set_reaction(bars, late, 0.05, 0.0)
    ev, _ = pead.score([_ev(late)], bars, SESSIONS)
    assert ev.iloc[0]["status"] == "incomplete"
    assert bool(ev.iloc[0]["signal"]) is True
    last_ok = SESSIONS[-21]
    assert pead.score([_ev(last_ok)], bars, SESSIONS)[0].iloc[0]["status"] == "ok"
    for sym, k in ((SYM, 1), (SYM, 20), (h6.BENCH, 7)):
        b = _bars()
        _set_reaction(b, A, 0.05, 0.0)
        b[sym].close[IDX[A] + k] = np.nan
        row = pead.score([_ev(A)], b, SESSIONS)[0].iloc[0]
        assert (row["status"], bool(row["signal"])) == ("unscorable", True), (sym, k)
        assert math.isnan(row["r"])
    b = _bars()
    b[SYM].close[IDX[A] + 21] = np.nan  # after the exit: does not matter
    assert pead.score([_ev(A)], b, SESSIONS)[0].iloc[0]["status"] == "ok"


def test_future_poisoning_changes_no_signal() -> None:
    """Bars after the close of a never change the reaction or the signal."""
    base = _bars()
    _set_reaction(base, A, 0.05, 0.01)
    poisoned = {s: h6.Bars(*(x.copy() for x in (b.open, b.high, b.low, b.close, b.volume)))
                for s, b in base.items()}  # fmt: skip
    i = IDX[A]
    rng = np.random.default_rng(3)
    for b in poisoned.values():
        b.close[i + 1 :] *= rng.uniform(0.5, 1.5, len(b.close) - i - 1)
        b.open[i + 1 :] *= rng.uniform(0.5, 1.5, len(b.open) - i - 1)
    a, _ = pead.score([_ev(A)], base, SESSIONS)
    b2, _ = pead.score([_ev(A)], poisoned, SESSIONS)
    assert a.iloc[0][["ear", "signal"]].tolist() == b2.iloc[0][["ear", "signal"]].tolist()
    assert a.iloc[0]["r"] != b2.iloc[0]["r"]


def test_events_outside_the_window_and_wrong_bars_are_refused() -> None:
    with pytest.raises(ValueError, match="outside the test window"):
        pead.score([_ev(date(2022, 12, 15))], _bars(), SESSIONS)
    with pytest.raises(ValueError, match="last session"):
        pead.score([_ev(A)], _bars(), SESSIONS[:-1])


# ------------------------------------------------------------------ gates

TEST_SESSIONS = [s for s in SESSIONS if s >= TEST_START]


def _frame(rs: list[float], days: list[date], signal: list[bool] | None = None,
           status: list[str] | None = None) -> pd.DataFrame:  # fmt: skip
    n = len(rs)
    return pd.DataFrame({"symbol": SYM, "fiscal": [f"F{i}" for i in range(n)], "a": days,
                         "surprise": 0.1, "ear": 0.01, "signal": signal or [True] * n,
                         "status": status or ["ok"] * n, "r": rs,
                         "r_stress": [x - 0.002 for x in rs], "price_return": rs,
                         "price_return_stress": rs})  # fmt: skip


def _spread(n: int) -> list[date]:
    step = len(TEST_SESSIONS) // n
    return [TEST_SESSIONS[i * step] for i in range(n)]


def test_gates_pass_and_each_gate_can_fail() -> None:
    days = _spread(200)
    good = _frame([0.02] * 200, days)
    others = _frame([-0.01] * 100, _spread(100), signal=[False] * 100)
    g = pead.gates(pd.concat([good, others], ignore_index=True), 0, TEST_SESSIONS)["gates"]
    assert g == {f"G{i}": True for i in range(1, 8)} | {"passes": True}
    assert pead.gates(_frame([0.02] * 149, _spread(149)), 0, TEST_SESSIONS)["gates"]["G1"] is False
    tiny = _frame([0.0015] * 200, days)  # positive, but not after 20 bps per side
    assert pead.gates(tiny, 0, TEST_SESSIONS)["gates"]["G4"] is False
    lucky = _frame([2.0] * 5 + [-0.01] * 195, days)
    assert pead.gates(lucky, 0, TEST_SESSIONS)["gates"]["G5"] is False
    assert pead.gates(good, 11, TEST_SESSIONS)["gates"]["G7"] is False  # 11 / 211 > 5%
    holes = _frame([0.02] * 200, days, status=["ok"] * 189 + ["unscorable"] * 11)
    assert pead.gates(holes, 0, TEST_SESSIONS)["gates"]["G7"] is False


def test_g3_compares_with_all_ok_events() -> None:
    sig = _frame([0.01] * 200, _spread(200))
    better = _frame([0.05] * 200, _spread(200), signal=[False] * 200)
    g = pead.gates(pd.concat([sig, better], ignore_index=True), 0, TEST_SESSIONS)["gates"]
    assert g["G3"] is False


def test_g6_needs_three_positive_years() -> None:
    days = _spread(200)
    years = [d.year for d in days]
    rs = [0.02 if y in (2023, 2024) else -0.03 for y in years]
    out = pead.gates(_frame(rs, days), 0, TEST_SESSIONS)
    assert out["positive_years"] == 2
    assert out["gates"]["G6"] is False


def test_incomplete_signals_are_left_out_of_g7() -> None:
    days = _spread(200)
    st = ["ok"] * 190 + ["incomplete"] * 10
    out = pead.gates(_frame([0.02] * 200, days, status=st), 0, TEST_SESSIONS)
    assert out["unscorable_share_of_signal"] == 0.0
    assert out["gates"]["G7"] is True


def test_block_bootstrap_matches_a_hand_written_reference() -> None:
    days = _spread(60)
    sig = _frame([0.03, -0.02, 0.01] * 20, days)
    got = pead.block_lower_bound(sig, TEST_SESSIONS)
    assert got == pead.block_lower_bound(sig, TEST_SESSIONS)
    n = len(TEST_SESSIONS)
    sums = np.array([sig[sig["a"] == s]["r"].sum() for s in TEST_SESSIONS])
    cnts = np.array([(sig["a"] == s).sum() for s in TEST_SESSIONS])
    rng = np.random.default_rng(20261130)
    stats = []
    assert pead.DRAWS == 10_000
    for _ in range(10_000):
        starts = rng.integers(0, n - 19, math.ceil(n / 20))
        pick = np.concatenate([np.arange(s, s + 20) for s in starts])[:n]
        c = cnts[pick].sum()
        stats.append(sums[pick].sum() / c if c else 0.0)
    assert got == pytest.approx(float(np.percentile(stats, 10)))


def test_report_tables_label_both_returns() -> None:
    t = pead.report_tables(_frame([0.02, -0.01], [A, A + timedelta(days=1)]))
    assert set(t["signal"]["overall"]) == {"r", "price_return"}
    assert t["signal"]["overall"]["r"]["n"] == 2


def test_empty_populations_fail_cleanly() -> None:
    """F-1111: no event at all, or every event no_reaction, gives counts and failed gates."""
    empty, nr = pead.score([], _bars(), SESSIONS)
    out = pead.gates(empty, nr, TEST_SESSIONS)
    assert out["gates"]["passes"] is False
    assert out["signal_ok_events"] == 0
    assert pead.report_tables(empty)["signal"]["overall"]["r"] == {"n": 0}
    bars = _bars()
    bars[SYM].close[IDX[A]] = np.nan
    gone, nr2 = pead.score([_ev(A)], bars, SESSIONS)
    assert (len(gone), nr2) == (0, 1)
    assert pead.gates(gone, nr2, TEST_SESSIONS)["gates"]["G7"] is False


def test_incomplete_comes_before_unscorable() -> None:
    bars = _bars()
    late = SESSIONS[-10]
    bars[SYM].close[IDX[late] + 3] = np.nan
    assert pead.score([_ev(late)], bars, SESSIONS)[0].iloc[0]["status"] == "incomplete"


def test_g5_ranks_zero_sessions_and_breaks_ties_by_date() -> None:
    days = _spread(10)
    # two positive sessions, the rest negative: zero-sum sessions are removed before losers
    rs = [1.0, 1.0] + [-0.1] * 8
    out = pead.gates(_frame(rs, days), 0, TEST_SESSIONS)
    removed = [date.fromisoformat(d) for d in out["top5_sessions_removed"]]
    assert removed[:2] == days[:2]
    assert all(d not in days for d in removed[2:])
    assert removed[2:] == sorted(removed[2:])  # ties (zero sums) go to the earlier date
    assert out["mean_r_without_top5"] == pytest.approx(-0.1)


def test_g7_thresholds_are_inclusive_at_five_percent() -> None:
    days = _spread(200)
    at = _frame([0.02] * 200, days, status=["ok"] * 190 + ["unscorable"] * 10)  # 10 / 200
    assert pead.gates(at, 0, TEST_SESSIONS)["gates"]["G7"] is True
    good = _frame([0.02] * 200, days)
    assert pead.gates(good, 10, TEST_SESSIONS)["no_reaction_share"] == pytest.approx(10 / 210)
    assert pead.gates(good, 10, TEST_SESSIONS)["gates"]["G7"] is True


def test_tables_give_both_returns_by_year_and_symbol() -> None:
    t = pead.report_tables(_frame([0.02, -0.01], [A, A + timedelta(days=1)]))
    year = t["all"]["by_year"]["2024"]
    assert set(year) == {"r", "price_return"}
    assert set(t["signal"]["by_symbol"][SYM]) == {"r", "price_return"}
