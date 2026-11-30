"""xtrend_v1 engine on synthetic prices only (no market data)."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from semiedge.backtest import xtrend as xt
from semiedge.data.calendar import TradingCalendar

CAL = TradingCalendar("XNYS")
START, END = date(2016, 1, 4), date(2018, 12, 31)


def _frames(drift: dict[str, float] | None = None, seed: int = 7) -> dict[str, pd.DataFrame]:
    sessions = CAL.sessions_in_range(START, END)
    idx = pd.DatetimeIndex([pd.Timestamp(s) for s in sessions])
    rng = np.random.default_rng(seed)
    out = {}
    for k, sym in enumerate(xt.UNIVERSE):
        mu = (drift or {}).get(sym, 0.0002 * (k - 5))
        close = 100 * np.exp(np.cumsum(mu + 0.01 * rng.standard_normal(len(idx))))
        open_ = close * (1 + 0.002 * rng.standard_normal(len(idx)))
        out[sym] = pd.DataFrame(
            {"open": open_, "high": np.maximum(open_, close) * 1.01,
             "low": np.minimum(open_, close) * 0.99, "close": close, "volume": 1e6},
            index=idx,
        )  # fmt: skip
    return out


def _panel(frames: dict[str, pd.DataFrame] | None = None) -> xt.Panel:
    panel, counts = xt.build_panel(frames or _frames(), CAL, start=START, end=END)
    assert set(counts) == set(xt.UNIVERSE)
    assert len(set(counts.values())) == 1  # every symbol fully covered, and counted
    return panel


def _closes(r12: dict[str, float]) -> pd.DataFrame:
    """Closes with 253 rows whose 12-month returns are exactly ``r12``."""
    rows = np.ones((xt.LOOKBACK + 1, len(xt.UNIVERSE)))
    for j, sym in enumerate(xt.UNIVERSE):
        rows[-1, j] = 1 + r12[sym]
    return pd.DataFrame(rows, columns=list(xt.UNIVERSE))


def test_decide_top_three_beating_cash_and_ties_by_name() -> None:
    r12 = dict.fromkeys(xt.UNIVERSE, -0.1) | {"SHY": 0.02, "GLD": 0.3, "TLT": 0.2, "EEM": 0.2,
                                             "SPY": 0.1}  # fmt: skip
    assert xt.decide(_closes(r12)) == {"GLD": 1 / 3, "EEM": 1 / 3, "TLT": 1 / 3}


def test_decide_fills_empty_slots_with_cash() -> None:
    r12 = dict.fromkeys(xt.UNIVERSE, -0.1) | {"SHY": 0.02, "QQQ": 0.05}
    assert xt.decide(_closes(r12)) == pytest.approx({"QQQ": 1 / 3, "SHY": 2 / 3})
    none = dict.fromkeys(xt.UNIVERSE, -0.1) | {"SHY": 0.0}
    assert xt.decide(_closes(none)) == {"SHY": 1.0}


def test_decide_needs_a_full_lookback() -> None:
    with pytest.raises(ValueError, match="fewer than 253"):
        xt.decide(_closes(dict.fromkeys(xt.UNIVERSE, 0.0)).iloc[1:])


def test_missing_session_fails_closed() -> None:
    frames = _frames()
    frames["DBC"] = frames["DBC"].drop(frames["DBC"].index[300])
    with pytest.raises(xt.XtrendDataError, match="DBC: 1 missing session"):
        xt.build_panel(frames, CAL, start=START, end=END)


def test_placeholder_bar_fails_closed() -> None:
    frames = _frames()
    i = frames["VNQ"].index[400]
    frames["VNQ"].loc[i, ["high", "low"]] = 50.0
    frames["VNQ"].loc[i, "volume"] = 10
    with pytest.raises(xt.XtrendDataError, match="VNQ: 1 placeholder"):
        xt.build_panel(frames, CAL, start=START, end=END)


def test_missing_symbol_fails_closed() -> None:
    frames = _frames()
    del frames["SHY"]
    with pytest.raises(xt.XtrendDataError, match="SHY: no bars"):
        xt.build_panel(frames, CAL, start=START, end=END)


def test_dividend_adjustment_check() -> None:
    idx = pd.date_range("2016-01-04", periods=500, freq="B")
    split = {"GLD": pd.Series(100.0, idx), "TLT": pd.Series(120.0, idx)}
    good = {"GLD": split["GLD"].copy(), "TLT": pd.Series(np.linspace(90.0, 120.0, 500), idx)}
    facts = xt.check_dividend_adjustment(good, split)
    assert facts["gld_sessions"] == 500
    assert facts["tlt_ratio_last_over_first"] > 1.05
    with pytest.raises(xt.XtrendDataError, match="TLT: dividend adjustment missing"):
        xt.check_dividend_adjustment({"GLD": good["GLD"], "TLT": split["TLT"]}, split)
    with pytest.raises(xt.XtrendDataError, match="GLD"):
        xt.check_dividend_adjustment({"GLD": good["GLD"] * 1.01, "TLT": good["TLT"]}, split)


def test_buy_and_hold_cost_arithmetic() -> None:
    panel = _panel()
    eq = xt.simulate(panel, xt.B2, cost_bps=10, first_decision=date(2016, 12, 1),
                     rebalance=False)  # fmt: skip
    first = xt.month_end_positions(panel.sessions)
    i = next(k for k in first if panel.sessions[k] >= date(2016, 12, 1)) + 1
    spy_open = panel.opens["SPY"].iloc[i]
    expected = (1 - 0.001) * panel.closes["SPY"].iloc[i:] / spy_open
    pd.testing.assert_series_equal(eq, expected, check_names=False, check_freq=False)


def _recorded(panel: xt.Panel) -> list[tuple[pd.Timestamp, dict[str, float]]]:
    seen: list[tuple[pd.Timestamp, dict[str, float]]] = []

    def rule(closes: pd.DataFrame) -> dict[str, float]:
        w = xt.decide(closes)
        seen.append((closes.index[-1], w))
        return w

    xt.simulate(panel, rule, cost_bps=5, first_decision=date(2017, 1, 1))
    return seen


def test_rule_sees_closes_up_to_the_decision_session_only() -> None:
    """The engine hands the rule exactly the closes through each month-end decision session."""
    panel = _panel()
    month_ends = [pd.Timestamp(panel.sessions[i]) for i in xt.month_end_positions(panel.sessions)
                  if panel.sessions[i] >= date(2017, 1, 1)]  # fmt: skip
    assert [t for t, _ in _recorded(panel)] == month_ends


def test_decisions_never_read_later_bars() -> None:
    """Future poisoning: random per-symbol changes to every bar after a decision session leave
    that decision and all earlier ones unchanged; the decision session comes from the calendar,
    not from what the rule saw."""
    panel = _panel()
    month_ends = [panel.sessions[i] for i in xt.month_end_positions(panel.sessions)
                  if panel.sessions[i] >= date(2017, 1, 1)]  # fmt: skip
    k = len(month_ends) // 2
    t = pd.Timestamp(month_ends[k])
    poisoned = xt.Panel(panel.sessions, panel.opens.copy(), panel.closes.copy())
    later = poisoned.closes.index > t
    rng = np.random.default_rng(1)
    poisoned.closes.loc[later] = poisoned.closes.loc[later] * rng.uniform(
        0.3, 3.0, (int(later.sum()), len(xt.UNIVERSE))
    )
    before, after = _recorded(panel), _recorded(poisoned)
    assert [w for _, w in after[: k + 1]] == [w for _, w in before[: k + 1]]
    assert [w for _, w in after] != [w for _, w in before]  # the poison does change later ones


def test_prefix_run_matches_full_run() -> None:
    panel = _panel()
    full = xt.simulate(panel, xt.decide, cost_bps=5, first_decision=date(2017, 1, 1))
    k = 600
    short = xt.Panel(panel.sessions[:k], panel.opens.iloc[:k], panel.closes.iloc[:k])
    part = xt.simulate(short, xt.decide, cost_bps=5, first_decision=date(2017, 1, 1))
    pd.testing.assert_series_equal(part, full.loc[part.index], check_freq=False)


def test_strong_trend_is_held_and_gates_compute() -> None:
    drift = dict.fromkeys(xt.UNIVERSE, -0.0003) | {"GLD": 0.001, "SHY": 0.00005, "SPY": 0.0002}
    panel = _panel(_frames(drift))
    args = {"first_decision": date(2017, 1, 1)}
    strat = xt.simulate(panel, xt.decide, cost_bps=5, **args)
    runs = {name: xt.simulate(panel, rule, cost_bps=c, **args)
            for name, rule in (("b1", xt.B1), ("b2", xt.B2), ("cash", xt.CASH_RULE))
            for c in (5,)}  # fmt: skip
    stress = {name: xt.simulate(panel, rule, cost_bps=10, **args)
              for name, rule in (("s", xt.decide), ("b1", xt.B1), ("b2", xt.B2),
                                 ("cash", xt.CASH_RULE))}  # fmt: skip
    g = xt.gates(
        strategy=strat, b1=runs["b1"], b2=runs["b2"], cash=runs["cash"],
        strategy_stress=stress["s"], b1_stress=stress["b1"], b2_stress=stress["b2"],
        cash_stress=stress["cash"],
    )  # fmt: skip
    assert set(g) == {"G1", "G2", "G3", "G4", "G5", "passes"}
    assert g["G1"] is True  # GLD's planted trend beats cash
    assert xt.cagr(strat) > xt.cagr(runs["b2"])


def test_month_end_positions() -> None:
    s = (date(2017, 1, 30), date(2017, 1, 31), date(2017, 2, 1), date(2017, 2, 28))
    assert xt.month_end_positions(s) == [1]
