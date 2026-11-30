"""H5 engine on synthetic minute bars only (no market data)."""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import session_bar_starts
from semiedge.research import h5

CAL = TradingCalendar("XNYS")
SYMS = (*h5.STOCKS, "SMH", "QQQ")


def _sessions(n: int, start: date = date(2019, 1, 2)) -> list[date]:
    return CAL.sessions_in_range(start, date(2019, 12, 31))[:n]


def _frames(sessions: list[date], seed: int = 0) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    out = {}
    for j, sym in enumerate(SYMS):
        parts = []
        price = 50.0 + j
        for s in sessions:
            grid = session_bar_starts(CAL, s, minutes=1)
            r = 0.001 * rng.standard_normal(len(grid))
            close = price * np.exp(np.cumsum(r))
            open_ = np.r_[price, close[:-1]]
            parts.append(pd.DataFrame(
                {"open": open_, "high": np.maximum(open_, close) * 1.0002,
                 "low": np.minimum(open_, close) * 0.9998, "close": close,
                 "volume": rng.integers(1_000, 5_000, len(grid)).astype(float)},
                index=grid,
            ))  # fmt: skip
            price = float(close[-1])
        out[sym] = pd.concat(parts)
    return out


def _cubes(frames: dict[str, pd.DataFrame], sessions: list[date]) -> dict[str, h5.Cube]:
    return {s: h5.cube(frames[s], sessions, CAL) for s in SYMS}


def _plant_burst(frame: pd.DataFrame, session: date, k: int, size: float) -> None:
    """Make bin k of ``session`` jump by ``size`` (log), carried through the rest of the day."""
    grid = session_bar_starts(CAL, session, minutes=1)
    later = grid[5 * k + 4 :]
    frame.loc[later, ["open", "high", "low", "close"]] *= math.exp(size)
    frame.loc[grid[5 * k + 4], "open"] /= math.exp(size)  # the jump happens inside the bin
    frame.loc[grid[5 * k + 4], "low"] = min(
        frame.loc[grid[5 * k + 4], "low"], frame.loc[grid[5 * k + 4], "open"]
    )


# ------------------------------------------------------------------ outcome rules


def _one_day(o: list[float], h: list[float], lo: list[float], c: list[float]) -> h5.Cube:
    n = len(o)
    pad = h5.MINUTES - n
    arr = [np.r_[np.array(x, dtype=float), np.full(pad, np.nan)][None, :] for x in (o, h, lo, c)]
    vol = np.r_[np.ones(n), np.full(pad, np.nan)][None, :]
    return h5.Cube((date(2019, 1, 2),), np.array([390]), arr[0], arr[1], arr[2], arr[3], vol)


def _path(minutes: int, entry_open: float = 100.0) -> tuple[list[float], ...]:
    flat = [entry_open] * minutes
    return list(flat), [entry_open * 1.0001] * minutes, [entry_open * 0.9999] * minutes, list(flat)


U = 0.01  # stop at 100 e^-0.01 = 99.005, target at 100 e^0.015 = 101.511
K = 2  # entry minute 15


def test_stop_target_and_time_exit() -> None:
    o, h, lo, c = _path(390)
    base = _one_day(o, h, lo, c)
    out = h5.outcome(base, 0, K, U)
    assert out.status == "ok"
    assert out.exit_price == pytest.approx(100.0)  # time exit at the close of minute 15 + 59
    hit = list(lo)
    hit[20] = 98.0
    assert h5.outcome(_one_day(o, h, hit, c), 0, K, U).exit_price == pytest.approx(
        100 * math.exp(-U)
    )
    up = list(h)
    up[20] = 102.0
    assert h5.outcome(_one_day(o, up, lo, c), 0, K, U).exit_price == pytest.approx(
        100 * math.exp(1.5 * U)
    )
    both_h, both_l = list(h), list(lo)
    both_h[20], both_l[20] = 102.0, 98.0
    assert h5.outcome(_one_day(o, both_h, both_l, c), 0, K, U).exit_price == pytest.approx(
        100 * math.exp(-U)
    )  # stop first in the same minute


def test_gap_through_a_barrier_fills_at_the_open() -> None:
    o, h, lo, c = _path(390)
    o[20], lo[20] = 97.0, 97.0
    assert h5.outcome(_one_day(o, h, lo, c), 0, K, U).exit_price == pytest.approx(97.0)
    o2, h2, lo2, c2 = _path(390)
    o2[20], h2[20] = 103.0, 103.0
    assert h5.outcome(_one_day(o2, h2, lo2, c2), 0, K, U).exit_price == pytest.approx(103.0)


def test_unfillable_and_unscorable() -> None:
    o, h, lo, c = _path(390)
    o[15] = np.nan
    assert h5.outcome(_one_day(o, h, lo, c), 0, K, U).status == "unfillable"
    o, h, lo, c = _path(390)
    c[40] = np.nan
    assert h5.outcome(_one_day(o, h, lo, c), 0, K, U).status == "unscorable"
    o, h, lo, c = _path(390)
    c[80] = np.nan  # after the 60-minute hold: does not matter
    assert h5.outcome(_one_day(o, h, lo, c), 0, K, U).status == "ok"


def test_flatten_before_the_close() -> None:
    o, h, lo, c = _path(390)
    c[384] = 105.0  # the minute ending at 15:55 (index 384) is the last one
    cube = _one_day(o, h, lo, c)
    k = 65  # bin ending 15:00: entry 15:00, hold to 15:59 is cut to 15:55
    assert h5.outcome(cube, 0, k, U).exit_price == pytest.approx(105.0)


def test_r_multiple() -> None:
    out = h5.Outcome("ok", 101.0, 100.0)
    assert h5.r_multiple(out, 0.01, 0.001) == pytest.approx((math.log(1.01) - 0.002) / 0.01)


# ------------------------------------------------------------------ bins, scales, window


def test_bins_and_windows_need_every_minute() -> None:
    sessions = _sessions(1)
    frames = _frames(sessions)
    grid = session_bar_starts(CAL, sessions[0], minutes=1)
    frames["NVDA"] = frames["NVDA"].drop(grid[12])  # minute 12 is in bin 2
    b = h5.bins(h5.cube(frames["NVDA"], sessions, CAL))
    assert not b.complete[0, 2]
    assert b.complete[0, 1]
    assert b.complete[0, 3]
    assert np.isnan(h5.window_ret(b, 3)[0, 4])  # window 1..4 contains bin 2
    assert not np.isnan(h5.window_ret(b, 1)[0, 4])


def test_sigma_needs_twenty_prior_sessions() -> None:
    sessions = _sessions(22)
    b = h5.bins(h5.cube(_frames(sessions)["AMD"], sessions, CAL))
    sig = h5.pooled_sigma(b.ret)
    assert np.isnan(sig[:20]).all()
    assert np.isfinite(sig[20])
    window = b.ret[0:20]
    assert sig[20] == pytest.approx(np.nanstd(window, ddof=1))


def test_bin_window_on_an_early_close() -> None:
    day = date(2019, 7, 3)  # 13:00 close: 210 minutes, 42 bins
    n_bins = np.array([42])
    allowed = h5.bin_end_allowed(n_bins)[0]
    assert allowed[2]
    assert allowed[39]  # ends 12:50 = close - 10
    assert not allowed[40]
    assert CAL.session_close(day) is not None
    full = h5.bin_end_allowed(np.array([78]))[0]
    assert full[65]  # ends 15:00
    assert not full[66]
    assert not full[1]  # ends 09:40


# ------------------------------------------------------------------ triggers and events


def _planted(n: int = 25) -> tuple[list[date], dict[str, pd.DataFrame]]:
    sessions = _sessions(n)
    frames = _frames(sessions)
    _plant_burst(frames["AMD"], sessions[22], 10, 0.02)
    _plant_burst(frames["AMD"], sessions[22], 12, 0.02)  # within the cooldown: no trigger
    _plant_burst(frames["AMD"], sessions[22], 30, 0.02)
    return sessions, frames


def test_planted_bursts_trigger_with_cooldown() -> None:
    sessions, frames = _planted()
    ev = h5.events(_cubes(frames, sessions))
    amd = ev[(ev["symbol"] == "AMD") & (ev["session"] == sessions[22])]
    assert 10 in set(amd["bin"])
    assert 12 not in set(amd["bin"])
    assert 30 in set(amd["bin"])
    assert ev["session"].min() >= sessions[20]  # no sigma before 20 sessions of history
    assert list(ev.columns[: len(h5.EVENT_COLUMNS)]) == list(h5.EVENT_COLUMNS)
    assert {"status", "R", "R_stress", "y"} <= set(ev.columns)
    assert set(h5.FEATURES) <= set(ev.columns)


def test_future_poisoning_changes_no_trigger_or_feature() -> None:
    """Changing every bar after a trigger's bin end leaves that trigger and its features."""
    sessions, frames = _planted()
    base = h5.events(_cubes(frames, sessions))
    poisoned = {s: f.copy() for s, f in frames.items()}
    grid = session_bar_starts(CAL, sessions[22], minutes=1)
    cut = grid[5 * 11]  # after bin 10's end
    rng = np.random.default_rng(9)
    for f in poisoned.values():
        later = f.index >= cut
        f.loc[later, ["open", "high", "low", "close"]] *= rng.uniform(0.9, 1.1, (later.sum(), 1))
        f.loc[later, "volume"] *= rng.uniform(0.1, 10.0, later.sum())
    again = h5.events(_cubes(poisoned, sessions))

    def before(ev: pd.DataFrame) -> pd.DataFrame:
        keep = (ev["session"] < sessions[22]) | (
            (ev["session"] == sessions[22]) & (ev["bin"] <= 10)
        )
        return ev.loc[keep, ["symbol", "session", "bin", *h5.FEATURES]].reset_index(drop=True)

    pd.testing.assert_frame_equal(before(again), before(base))
    assert len(before(base)) > 0


def test_prefix_run_matches_full_run() -> None:
    sessions, frames = _planted(26)
    full = h5.events(_cubes(frames, sessions))
    short = sessions[:23]
    part = h5.events(_cubes({s: f[f.index < pd.Timestamp(sessions[23], tz="UTC")]
                             for s, f in frames.items()}, short))  # fmt: skip
    cols = ["symbol", "session", "bin", "status", "R", "R_stress", *h5.FEATURES]
    expected = full[full["session"] <= short[-1]][cols].reset_index(drop=True)
    pd.testing.assert_frame_equal(part[cols].reset_index(drop=True), expected)


def test_missing_benchmark_is_refused() -> None:
    sessions = _sessions(2)
    cubes = _cubes(_frames(sessions), sessions)
    del cubes["SMH"]
    with pytest.raises(ValueError, match="SMH: no minute data"):
        h5.events(cubes)


def test_features_first_then_outcomes() -> None:
    """F-563: triggers and features exist without outcomes; attaching outcomes later is equal."""
    sessions, frames = _planted()
    cubes = _cubes(frames, sessions)
    bare = h5.events(cubes, with_outcomes=False)
    assert list(bare.columns) == list(h5.EVENT_COLUMNS)
    pd.testing.assert_frame_equal(h5.attach_outcomes(cubes, bare), h5.events(cubes))


def test_no_trigger_keeps_the_schema() -> None:
    """F-565: zero events still give the full column set."""
    sessions = _sessions(3)
    ev = h5.events(_cubes(_frames(sessions), sessions))  # under 20 sessions: no sigma, no trigger
    assert ev.empty
    assert list(ev.columns[: len(h5.EVENT_COLUMNS)]) == list(h5.EVENT_COLUMNS)
    assert {"status", "R", "R_stress", "y"} <= set(ev.columns)
