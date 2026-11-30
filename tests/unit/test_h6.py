"""H6 engine and runner on synthetic daily bars only (no market data)."""

from __future__ import annotations

import math
from datetime import date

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
