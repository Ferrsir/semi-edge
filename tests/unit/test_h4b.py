"""H4b engine and runner on synthetic minute bars and numbers only (no market data)."""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import session_bar_starts
from semiedge.research import h4b, h5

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


def _plant(frame: pd.DataFrame, session: date, k: int, size: float) -> None:
    """Move bin k of ``session`` by ``size`` (log) inside its last minute, carried to the close."""
    grid = session_bar_starts(CAL, session, minutes=1)
    at = grid[5 * k + 4]
    frame.loc[grid[5 * k + 4 :], ["open", "high", "low", "close"]] *= math.exp(size)
    frame.loc[at, "open"] /= math.exp(size)
    frame.loc[at, "low"] = min(frame.loc[at, "low"], frame.loc[at, "open"], frame.loc[at, "close"])
    frame.loc[at, "high"] = max(frame.loc[at, "high"], frame.loc[at, "open"])


# ------------------------------------------------------------------ outcome over two sessions


U = 0.01  # stop 100 e^-0.01 = 99.005, target 100 e^0.015 = 101.511
K = 2  # entry minute 15 of session 0


def _two_days(mpd: tuple[int, ...] = (390, 390)) -> dict[str, np.ndarray]:
    days = len(mpd)
    arr = {k: np.full((days, h5.MINUTES), np.nan) for k in ("open", "high", "low", "close")}
    for d, n in enumerate(mpd):
        arr["open"][d, :n] = arr["close"][d, :n] = 100.0
        arr["high"][d, :n], arr["low"][d, :n] = 100.01, 99.99
    return arr


def _cube(arr: dict[str, np.ndarray], mpd: tuple[int, ...] = (390, 390)) -> h5.Cube:
    sessions = tuple(_sessions(len(mpd)))
    vol = np.where(np.isnan(arr["close"]), np.nan, 1.0)
    return h5.Cube(sessions, np.array(mpd), arr["open"], arr["high"], arr["low"], arr["close"],
                   vol)  # fmt: skip


def test_time_exit_is_the_minute_ending_close_minus_5_of_the_next_session() -> None:
    arr = _two_days()
    arr["close"][1, 384] = 100.5  # minute 15:54-15:55 of session d + 1
    arr["close"][1, 385] = 90.0  # after the last minute: never used
    out = h4b.outcome(_cube(arr), 0, K, U)
    assert out.status == "ok"
    assert out.exit_price == pytest.approx(100.5)
    arr["close"][0, 389] = 100.7  # session d's close is not an exit
    assert h4b.outcome(_cube(arr), 0, K, U).exit_price == pytest.approx(100.5)


def test_an_overnight_gap_through_a_barrier_fills_at_the_next_open() -> None:
    arr = _two_days()
    arr["open"][1, 0] = arr["low"][1, 0] = 97.0
    assert h4b.outcome(_cube(arr), 0, K, U).exit_price == pytest.approx(97.0)
    arr = _two_days()
    arr["open"][1, 0] = arr["high"][1, 0] = 104.0
    assert h4b.outcome(_cube(arr), 0, K, U).exit_price == pytest.approx(104.0)


def test_barriers_within_the_hold_and_stop_first() -> None:
    arr = _two_days()
    arr["high"][1, 100] = 102.0
    assert h4b.outcome(_cube(arr), 0, K, U).exit_price == pytest.approx(100 * math.exp(1.5 * U))
    arr["low"][1, 100] = 98.0  # both in the same minute: stop first
    assert h4b.outcome(_cube(arr), 0, K, U).exit_price == pytest.approx(100 * math.exp(-U))
    arr = _two_days()
    arr["low"][0, 200] = 98.0  # the same session still counts
    arr["high"][1, 5] = 102.0
    assert h4b.outcome(_cube(arr), 0, K, U).exit_price == pytest.approx(100 * math.exp(-U))


def test_status_order_incomplete_unfillable_unscorable() -> None:
    arr = _two_days((390,))
    arr["open"][0, 15] = np.nan
    assert h4b.outcome(_cube(arr, (390,)), 0, K, U).status == "incomplete"  # before unfillable
    arr = _two_days()
    arr["open"][0, 15] = np.nan
    arr["close"][1, 10] = np.nan
    assert h4b.outcome(_cube(arr), 0, K, U).status == "unfillable"  # before unscorable
    for d, i in ((0, 389), (1, 0), (1, 384)):  # rest of d, first and last minute of d + 1
        arr = _two_days()
        arr["close"][d, i] = np.nan
        assert h4b.outcome(_cube(arr), 0, K, U).status == "unscorable", (d, i)
    arr = _two_days()
    arr["close"][1, 385] = np.nan  # after the last minute: not scheduled
    arr["close"][0, 14] = np.nan  # before the entry minute: not in the window
    assert h4b.outcome(_cube(arr), 0, K, U).status == "ok"


def test_an_early_close_on_the_next_session() -> None:
    mpd = (390, 210)  # session d + 1 closes at 13:00
    arr = _two_days(mpd)
    arr["close"][1, 204] = 100.3  # the minute ending 12:55
    assert h4b.outcome(_cube(arr, mpd), 0, K, U).exit_price == pytest.approx(100.3)


# ------------------------------------------------------------------ triggers and features


def _planted(n: int = 26) -> tuple[list[date], dict[str, pd.DataFrame]]:
    sessions = _sessions(n)
    frames = _frames(sessions)
    _plant(frames["AMD"], sessions[22], 10, -0.02)
    _plant(frames["AMD"], sessions[22], 12, -0.02)  # within the cooldown: no trigger
    _plant(frames["AMD"], sessions[22], 30, -0.02)
    _plant(frames["NVDA"], sessions[22], 30, -0.02)
    _plant(frames["MU"], sessions[22], 40, 0.03)  # a jump up is not a dip
    return sessions, frames


def test_planted_dips_trigger_with_cooldown_and_jumps_do_not() -> None:
    sessions, frames = _planted()
    ev = h4b.events(_cubes(frames, sessions))
    day = ev[ev["session"] == sessions[22]]
    amd = day[day["symbol"] == "AMD"]
    assert {10, 30} <= set(amd["bin"])
    assert 12 not in set(amd["bin"])
    assert 40 not in set(day[day["symbol"] == "MU"]["bin"])
    assert ev["session"].min() >= sessions[20]
    assert {"exit_session", "status", "R", "R_stress", "y"} <= set(ev.columns)


def test_features_17_and_18_count_dip_triggers() -> None:
    sessions, frames = _planted()
    ev = h4b.events(_cubes(frames, sessions))
    day = ev[ev["session"] == sessions[22]]
    amd30 = day[(day["symbol"] == "AMD") & (day["bin"] == 30)].iloc[0]
    assert amd30["f17"] == float(((day["symbol"] == "AMD") & (day["bin"] < 30)).sum())
    assert amd30["f18"] == float((day["bin"] == 30).sum())
    assert amd30["f18"] >= 2  # AMD and NVDA both dip in bin 30


def test_future_poisoning_changes_no_trigger_or_feature() -> None:
    """Changing every bar after a trigger's bin end leaves that trigger and its features."""
    sessions, frames = _planted()
    base = h4b.events(_cubes(frames, sessions))
    poisoned = {s: f.copy() for s, f in frames.items()}
    cut = session_bar_starts(CAL, sessions[22], minutes=1)[5 * 11]  # after bin 10's end
    rng = np.random.default_rng(9)
    for f in poisoned.values():
        later = f.index >= cut
        f.loc[later, ["open", "high", "low", "close"]] *= rng.uniform(0.9, 1.1, (later.sum(), 1))
        f.loc[later, "volume"] *= rng.uniform(0.1, 10.0, later.sum())
    again = h4b.events(_cubes(poisoned, sessions))

    def before(ev: pd.DataFrame) -> pd.DataFrame:
        keep = (ev["session"] < sessions[22]) | (
            (ev["session"] == sessions[22]) & (ev["bin"] <= 10)
        )
        return ev.loc[keep, ["symbol", "session", "bin", *h5.FEATURES]].reset_index(drop=True)

    pd.testing.assert_frame_equal(before(again), before(base))
    assert (before(base)["session"] == sessions[22]).any()
    # F-921: future missingness too. Delete every later minute of every symbol.
    holes = {s: f[f.index < cut] for s, f in frames.items()}
    gone = h4b.events(_cubes(holes, sessions), with_outcomes=False)
    pd.testing.assert_frame_equal(before(gone), before(base))
    # and a single missing minute later in the same session
    one = {s: f.copy() for s, f in frames.items()}
    one["AMD"] = one["AMD"].drop(session_bar_starts(CAL, sessions[22], minutes=1)[300])
    pd.testing.assert_frame_equal(before(h4b.events(_cubes(one, sessions))), before(base))


def test_prefix_run_matches_full_run_through_the_last_session() -> None:
    """F-922: triggers and features match through the prefix's last session; outcomes match
    before it, and the last session's events are incomplete in the prefix."""
    sessions, frames = _planted(26)
    _plant(frames["AVGO"], sessions[23], 20, -0.03)  # a trigger on the prefix's last session
    full = h4b.events(_cubes(frames, sessions))
    short = sessions[:24]
    cut = pd.Timestamp(sessions[24], tz="UTC")
    part = h4b.events(_cubes({s: f[f.index < cut] for s, f in frames.items()}, short))
    keys = ["symbol", "session", "bin", "u", *h5.FEATURES]
    a = part[part["session"] <= short[-1]][keys].reset_index(drop=True)
    b = full[full["session"] <= short[-1]][keys].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)
    last = part[part["session"] == short[-1]]
    assert ((last["symbol"] == "AVGO") & (last["bin"] == 20)).any()
    assert (last["status"] == "incomplete").all()
    assert last["exit_session"].isna().all()
    outs = ["symbol", "session", "bin", "exit_session", "status", "R", "R_stress"]
    pd.testing.assert_frame_equal(
        part[part["session"] < short[-1]][outs].reset_index(drop=True),
        full[full["session"] < short[-1]][outs].reset_index(drop=True),
    )
    assert (full[full["session"] == short[-1]]["status"] != "incomplete").all()


def test_features_first_then_outcomes() -> None:
    sessions, frames = _planted()
    cubes = _cubes(frames, sessions)
    bare = h4b.events(cubes, with_outcomes=False)
    assert "status" not in bare.columns
    pd.testing.assert_frame_equal(h4b.attach_outcomes(cubes, bare), h4b.events(cubes))


def test_h5_default_trigger_is_unchanged() -> None:
    sessions, frames = _planted()
    cubes = _cubes(frames, sessions)
    pd.testing.assert_frame_equal(
        h5.events(cubes, with_outcomes=False),
        h5.events(cubes, with_outcomes=False, trigger=h5.triggers),
    )


# ------------------------------------------------------------------ runner

rh = pytest.importorskip("semiedge.research.run_h4b")
pytest.importorskip("sklearn")


def _ev(years: list[int], exits: list[date | None]) -> pd.DataFrame:
    return pd.DataFrame({"year": years, "exit_session": pd.Series(exits, dtype=object)})


def test_label_boundary_leaves_out_events_exiting_in_the_prediction_year() -> None:
    ev = _ev([2019, 2019, 2020, 2020, 2021],
             [date(2019, 12, 30), date(2020, 1, 2), date(2020, 6, 1), date(2021, 1, 4),
              date(2021, 3, 1)])  # fmt: skip
    train, left = rh.training_set(ev, 2020)
    assert list(train.index) == [0]
    assert left == 1
    train, left = rh.training_set(ev, 2021)
    assert list(train.index) == [0, 1, 2]
    assert left == 1
    none_exit = _ev([2019], [None])
    train, left = rh.training_set(none_exit, 2020)
    assert train.empty
    assert left == 1


def test_engine_paths_cover_the_inherited_code() -> None:
    assert {"src/semiedge/research/h5.py", "src/semiedge/research/run_h5.py",
            "src/semiedge/research/h4b.py", "src/semiedge/research/run_h4b.py"} <= set(
        rh.ENGINE_PATHS)  # fmt: skip
    for p in rh.ENGINE_PATHS:
        assert (rh.ROOT / p).exists(), p


def _v(rs: list[float], days: list[date], status: list[str] | None = None) -> pd.DataFrame:
    return pd.DataFrame({"R": rs, "R_stress": [r - 0.05 for r in rs], "session": days,
                         "status": status or ["ok"] * len(rs)})  # fmt: skip


def test_y_gates_pass_fail_and_leave_incomplete_out_of_y6() -> None:
    sessions = [date(2023, 1, 3) + timedelta(days=i) for i in range(60)]
    days = [sessions[i % 60] for i in range(240)]
    ev = _v([0.3] * 240, days)
    ev.loc[200:, "R"] = 0.0
    sc = np.r_[np.ones(200), np.zeros(40)]
    g = rh.y_gates(ev, sc, 0.5, sessions)["gates"]
    assert g == {"Y1": True, "Y2": True, "Y3": True, "Y4": True, "Y5": True, "Y6": True,
                 "passes": True}  # fmt: skip
    # 20 incomplete events would break Y6 if counted as missing; they are left out
    st = ["ok"] * 180 + ["incomplete"] * 20 + ["ok"] * 40
    out = rh.y_gates(_v([0.3] * 180 + [np.nan] * 20 + [0.0] * 40, days, st), sc, 0.5, sessions)
    assert out["gates"]["Y6"] is True
    assert out["incomplete_left_out"] == 20
    holes = _v([0.3] * 200, days[:200], ["ok"] * 189 + ["unscorable"] * 11)
    assert rh.y_gates(holes, np.ones(200), 0.5, sessions)["gates"]["Y6"] is False
    lucky = _v([5.0] * 5 + [-0.1] * 195, sessions[:5] + [sessions[5 + i % 55] for i in range(195)])
    assert rh.y_gates(lucky, np.ones(200), 0.5, sessions)["gates"]["Y5"] is False


def test_block_bootstrap_is_seeded_counts_empty_sessions_and_uses_5_session_blocks() -> None:
    sessions = [date(2023, 1, 3) + timedelta(days=i) for i in range(30)]
    acc = _v([1.0, -0.5, 0.2] * 10, sessions[:10] * 3)
    a, b = rh.block_lower_bound(acc, sessions), rh.block_lower_bound(acc, sessions)
    assert a == b
    assert a < acc["R"].mean()
    assert rh.block_lower_bound(_v([0.4] * 30, sessions), sessions) == pytest.approx(0.4)
    # reference: the same draw written out by hand
    sums = np.array([acc[acc["session"] == s]["R"].sum() for s in sessions])
    cnts = np.array([(acc["session"] == s).sum() for s in sessions])
    rng = np.random.default_rng(20261130)
    stats = []
    for _ in range(rh.DRAWS):
        starts = rng.integers(0, 26, 6)  # N - 4 = 26 starts, ceil(30 / 5) = 6 blocks
        idx = np.concatenate([np.arange(s, s + 5) for s in starts])[:30]
        c = cnts[idx].sum()
        stats.append(sums[idx].sum() / c if c else 0.0)
    assert a == pytest.approx(float(np.percentile(stats, 10)))


def test_summary_counts_incomplete_separately() -> None:
    ev = _v([0.2, np.nan, np.nan, np.nan], [date(2023, 1, 3)] * 4,
            ["ok", "incomplete", "unfillable", "unscorable"])  # fmt: skip
    s = rh.summary(ev, np.ones(4), 0.5)
    assert (s["incomplete"], s["unfillable"], s["unscorable"], s["accepted"]) == (1, 1, 1, 1)
    assert s["selected_incomplete"] == 1


def _dev_events(n_per_year: int, informative: bool) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    rows = []
    for year in (2019, 2020, 2021, 2022):
        x = rng.standard_normal((n_per_year, len(h5.FEATURES)))
        y = x[:, 0] + (0.0 if informative else 5.0) * rng.standard_normal(n_per_year) > 0
        for i in range(n_per_year):
            d = date(year, 3, 1) + timedelta(days=i % 200)
            rows.append({"session": d, "exit_session": d + timedelta(days=1), "symbol": "AMD",
                         "bin": 10, "status": "ok", "y": int(y[i]),
                         "R": 0.5 if y[i] else -0.4, "R_stress": 0.4 if y[i] else -0.5,
                         **dict(zip(h5.FEATURES, x[i], strict=True))})  # fmt: skip
        # year-boundary events: triggered on the last session, exiting in the next year (F-923)
        for j in range(BOUNDARY):
            rows.append({**rows[-1 - j], "session": date(year, 12, 30),
                         "exit_session": date(year + 1, 1, 2)})  # fmt: skip
    frame = pd.DataFrame(rows)
    last = frame["session"] == date(2022, 12, 30)
    frame.loc[last, "status"] = "incomplete"  # no session after D: label unavailable
    frame.loc[last, ["R", "R_stress"]] = np.nan
    frame.loc[last, "exit_session"] = None
    return frame


BOUNDARY = 7


@pytest.mark.parametrize(("informative", "passes"), [(True, True), (False, False)])
def test_development_gates_d1_and_d2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, informative: bool, passes: bool
) -> None:
    ev = _dev_events(1500, informative)
    monkeypatch.setattr(rh, "check_cache", lambda *a, **k: None)
    monkeypatch.setattr(rh, "report_hashes", lambda *a, **k: {})
    monkeypatch.setattr(rh, "input_provenance", lambda *a, **k: {})
    monkeypatch.setattr(rh, "load_events", lambda *a, **k: (ev.copy(), {}))
    seen: list[pd.DataFrame] = []
    real_fit = rh.fit

    def spy(train: pd.DataFrame) -> object:
        seen.append(train.copy())
        return real_fit(train)

    monkeypatch.setattr(rh, "fit", spy)
    report: dict[str, object] = {}
    rh.develop(tmp_path, tmp_path, report)
    # every fold's fit input exits before its prediction year; the boundary events are left out
    for (_, test_year), train in zip(rh.FOLDS, seen, strict=False):
        assert all(x < date(test_year, 1, 1) for x in train["exit_session"])
        assert (train["session"] == date(test_year - 1, 12, 30)).sum() == 0
    folds = report["folds"]
    assert isinstance(folds, list)
    assert [f["train_left_out_by_label_boundary"] for f in folds] == [BOUNDARY] * 3
    assert report["label_unavailable_in_d"] == BOUNDARY
    if passes:  # the final model sees all of D, boundary events included, never an incomplete one
        final = seen[-1]
        assert len(seen) == len(rh.FOLDS) + 1
        assert (final["session"] == date(2021, 12, 30)).sum() == BOUNDARY
        assert final[final["status"] == "ok"]["exit_session"].notna().all()
    gates = report["development_gates"]
    assert isinstance(gates, dict)
    assert gates["D1_auc_at_least_0.55"] is passes
    assert ("threshold" in report) is passes
    assert (tmp_path / rh.MODEL_PKL).exists() is passes
