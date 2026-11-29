"""1-minute validation report (lead-lag plan, step 3): hand-built bars only."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import INTRADAY_INDEX_NAME, session_bar_starts
from semiedge.research.minute_validation import _runs, validate

CAL = TradingCalendar()
DAY = date(2026, 11, 13)
NEXT = date(2026, 11, 16)


def _frame(sessions: list[date], drop: slice | None = None, zero: slice | None = None):
    idx = session_bar_starts(CAL, sessions[0], minutes=1)
    for s in sessions[1:]:
        idx = idx.append(session_bar_starts(CAL, s, minutes=1))
    n = len(idx)
    f = pd.DataFrame(
        {"open": np.full(n, 100.0), "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1000.0},
        index=pd.DatetimeIndex(idx, name=INTRADAY_INDEX_NAME),
    )
    if zero is not None:
        f.iloc[zero, f.columns.get_loc("volume")] = 0.0
    if drop is not None:
        f = f.drop(f.index[drop])
    return f, "ab" * 32, datetime(2026, 11, 28, tzinfo=UTC).isoformat()


def test_runs_finds_every_block():
    assert _runs(np.array([0, 1, 1, 0, 1], dtype=bool)) == [(1, 2), (4, 4)]
    assert _runs(np.zeros(3, dtype=bool)) == []


def test_counts_missing_zero_volume_and_probable_halts():
    frames = {
        "AAA": _frame([DAY, NEXT], drop=slice(100, 110), zero=slice(200, 203)),
        "BBB": _frame([DAY, NEXT]),
        "CCC": _frame([DAY, NEXT]),
    }
    reports = {
        r.symbol: r
        for r in validate(frames, ("AAA", "BBB", "CCC", "DDD"), start=DAY, end=NEXT, calendar=CAL)
    }
    a = reports["AAA"]
    assert a.expected_minutes == 780
    assert a.missing_minutes == 13  # 10 dropped + 3 zero-volume
    assert a.zero_volume_minutes == 3
    assert a.probable_halts == []  # DDD has no file: 2 of 3 peers trading is under 75%
    three = validate(frames, ("AAA", "BBB", "CCC"), start=DAY, end=NEXT, calendar=CAL)[0]
    assert [h["minutes"] for h in three.probable_halts] == [
        10
    ]  # the 3-minute zero run is too short
    assert reports["BBB"].missing_minutes == 0
    assert reports["DDD"].present_minutes == 0  # no file: everything missing, nothing invented
    assert reports["DDD"].sha256 is None


def test_a_gap_spanning_two_sessions_is_two_runs_not_one():
    frames = {"AAA": _frame([DAY, NEXT], drop=slice(386, 394)), "BBB": _frame([DAY, NEXT])}
    a = validate(frames, ("AAA", "BBB"), start=DAY, end=NEXT, calendar=CAL)[0]
    assert a.missing_minutes == 8
    assert a.probable_halts == []  # 4 + 4 minutes: neither run reaches 5


# ------------------------------------------------- F-266..F-270 (Codex review of 27d6495)


def test_flat_low_volume_bars_count_as_missing_and_are_reported():
    f, h, ts = _frame([DAY])
    f.iloc[50:52, f.columns.get_loc("high")] = 100.0
    f.iloc[50:52, f.columns.get_loc("low")] = 100.0
    f.iloc[50:52, f.columns.get_loc("volume")] = 1.0
    a = validate({"AAA": (f, h, ts)}, ("AAA",), start=DAY, end=DAY, calendar=CAL)[0]
    assert (a.missing_minutes, a.placeholder_minutes) == (2, 2)


def test_malformed_frames_are_refused_not_counted():
    import pytest

    from semiedge.data.schema import DataSchemaError

    f, h, ts = _frame([DAY])
    f.iloc[3, f.columns.get_loc("high")] = 50.0  # below open/close
    with pytest.raises(DataSchemaError):
        validate({"AAA": (f, h, ts)}, ("AAA",), start=DAY, end=DAY, calendar=CAL)


def test_a_halt_needs_every_minute_missing_while_peers_trade():
    frames = {"AAA": _frame([DAY], drop=slice(100, 120))}
    for peer in ("BBB", "CCC", "EEE"):
        frames[peer] = _frame([DAY], drop=slice(100, 105))  # peers also miss the first five
    a = validate(frames, ("AAA", "BBB", "CCC", "EEE"), start=DAY, end=DAY, calendar=CAL)[0]
    assert [h["minutes"] for h in a.probable_halts] == [15]


def test_peers_without_files_count_as_absent():
    frames = {"AAA": _frame([DAY], drop=slice(100, 110)), "BBB": _frame([DAY])}
    a = validate(frames, ("AAA", "BBB", "CCC", "DDD", "EEE"), start=DAY, end=DAY, calendar=CAL)[0]
    assert a.probable_halts == []  # 1 of 4 peers trading is 25%, under 75%


def test_a_range_without_sessions_is_an_explicit_error():
    import pytest

    with pytest.raises(ValueError, match="no trading session"):
        validate(
            {"AAA": _frame([DAY])},
            ("AAA",),
            start=date(2026, 11, 14),
            end=date(2026, 11, 15),
            calendar=CAL,
        )
