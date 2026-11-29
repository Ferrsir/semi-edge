"""Data validation report for the lead-lag program's 1-minute bars (plan, "Data" and step 3).

Runs before any statistic. For each symbol it counts the regular-session minutes the calendar
expects, the minutes present, missing minutes, zero-volume minutes (missing under the plan) and
probable halts (a run of at least ``HALT_MIN_RUN`` consecutive missing minutes inside a session
while most other symbols have bars). It also records each cache file's SHA-256 so the report can
be matched to its exact inputs. It never forward-fills and never repairs anything.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import IntradayBarStore, allowed_bar_starts, validate_intraday_frame
from semiedge.data.quality import placeholder_mask
from semiedge.data.schema import Adjustment, DataFeed

HALT_MIN_RUN = 5  # consecutive missing minutes inside a session
HALT_PEER_SHARE = 0.75  # ...while at least this share of the other symbols have that minute


@dataclass
class SymbolReport:
    symbol: str
    sha256: str | None
    fetched_at: str | None
    expected_minutes: int
    present_minutes: int
    missing_minutes: int
    zero_volume_minutes: int
    placeholder_minutes: int  # flat bars on volume under 1,000 (shared rule), counted missing
    sessions_expected: int
    sessions_with_no_bars: int
    sessions_under_95pct: int
    probable_halts: list[dict[str, Any]] = field(default_factory=list)
    first_bar: str | None = None
    last_bar: str | None = None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _runs(missing: np.ndarray) -> list[tuple[int, int]]:
    """``(first, last)`` positions of each run of True values."""
    padded = np.concatenate(([False], missing, [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def _halts(
    has: np.ndarray, peer_share: np.ndarray, session_of: pd.Index, expected: pd.DatetimeIndex
) -> list[dict[str, Any]]:
    """Runs of >= HALT_MIN_RUN minutes, each missing here while >= 75% of peers trade (F-268)."""
    out: list[dict[str, Any]] = []
    qualifies = ~has & (peer_share >= HALT_PEER_SHARE)
    positions = pd.Series(np.arange(len(has))).groupby(np.asarray(session_of)).agg(["min", "max"])
    for day, (lo, hi) in positions.iterrows():
        for a, b in _runs(qualifies[lo : hi + 1]):
            if b - a + 1 >= HALT_MIN_RUN:
                out.append(
                    {"session": str(day), "first_missing": expected[lo + a].isoformat(),
                     "minutes": b - a + 1}
                )  # fmt: skip
    return out


def load_minute_frames(
    data_dir: Path, symbols: tuple[str, ...], *, feed: DataFeed, adjustment: Adjustment
) -> dict[str, tuple[pd.DataFrame, str, str]]:
    """``symbol -> (frame, sha256, fetched_at)`` for every symbol with a 1-minute cache file."""
    store = IntradayBarStore(data_dir, minutes=1)
    out: dict[str, tuple[pd.DataFrame, str, str]] = {}
    for sym in symbols:
        series = store.read(sym, feed=feed, adjustment=adjustment)
        if series is None:
            continue
        path = store._path(sym, feed, adjustment)
        out[sym] = (series.frame, _sha256(path), series.fetched_at.isoformat())
    return out


def validate(
    frames: dict[str, tuple[pd.DataFrame, str, str]],
    symbols: tuple[str, ...],
    *,
    start: date,
    end: date,
    calendar: TradingCalendar,
) -> list[SymbolReport]:
    sessions = calendar.sessions_in_range(start, end)
    if not sessions:  # F-270
        raise ValueError("the range contains no trading session")
    for sym, (frame, _, _) in frames.items():  # F-267: count only contract-valid frames
        validate_intraday_frame(frame, symbol=sym, calendar=calendar, minutes=1)
    expected = allowed_bar_starts(calendar, sessions, minutes=1)
    ny = expected.tz_convert("America/New_York")
    session_of = pd.Index([ts.date() for ts in ny])
    # presence matrix (minutes x symbols); zero-volume minutes count as missing (plan, Data)
    present = pd.DataFrame(False, index=expected, columns=list(symbols))
    for sym in symbols:
        if sym in frames:
            frame = frames[sym][0]
            ok = frame.index[~placeholder_mask(frame)]  # F-266: shared placeholder rule
            present.loc[present.index.intersection(ok), sym] = True
    reports: list[SymbolReport] = []
    for sym in symbols:
        if sym not in frames:
            reports.append(
                SymbolReport(
                    symbol=sym,
                    sha256=None,
                    fetched_at=None,
                    expected_minutes=len(expected),
                    present_minutes=0,
                    missing_minutes=len(expected),
                    zero_volume_minutes=0,
                    placeholder_minutes=0,
                    sessions_expected=len(sessions),
                    sessions_with_no_bars=len(sessions),
                    sessions_under_95pct=len(sessions),
                )
            )
            continue
        frame, digest, fetched = frames[sym]
        in_window = frame.index[(frame.index >= expected[0]) & (frame.index <= expected[-1])]
        window = frame.loc[in_window]
        zero = int((window["volume"].to_numpy() <= 0).sum())
        flat = int(placeholder_mask(window).sum()) - zero
        has = present[sym].to_numpy()
        per_session = pd.Series(has).groupby(session_of).agg(["sum", "size"])
        others = [s for s in symbols if s != sym]  # F-269: a peer without a file is absent
        peer_share = present[others].mean(axis=1).to_numpy() if others else np.zeros(len(has))
        halts = _halts(has, peer_share, session_of, expected)
        reports.append(
            SymbolReport(
                symbol=sym,
                sha256=digest,
                fetched_at=fetched,
                expected_minutes=len(expected),
                present_minutes=int(has.sum()),
                missing_minutes=int(len(has) - has.sum()),
                zero_volume_minutes=zero,
                placeholder_minutes=flat,
                sessions_expected=len(sessions),
                sessions_with_no_bars=int((per_session["sum"] == 0).sum()),
                sessions_under_95pct=int((per_session["sum"] < 0.95 * per_session["size"]).sum()),
                probable_halts=halts,
                first_bar=frame.index[0].isoformat() if len(frame) else None,
                last_bar=frame.index[-1].isoformat() if len(frame) else None,
            )
        )
    return reports


def to_markdown(reports: list[SymbolReport], *, start: date, end: date, command: str) -> str:
    lines = [
        f"# 1-minute data validation, {start}..{end}",
        "",
        f"Command: `{command}`",
        "",
        "| Symbol | Present / expected minutes | Missing | Zero volume | Flat, low volume | "
        "Sessions without bars | Sessions under 95% | Probable halts | SHA-256 (first 16) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        lines.append(
            f"| {r.symbol} | {r.present_minutes:,} / {r.expected_minutes:,} | "
            f"{r.missing_minutes:,} | "
            f"{r.zero_volume_minutes:,} | {r.placeholder_minutes:,} | {r.sessions_with_no_bars} | "
            f"{r.sessions_under_95pct} | "
            f"{len(r.probable_halts)} | `{(r.sha256 or 'absent')[:16]}` |"
        )
    return "\n".join(lines) + "\n"


def report_dict(reports: list[SymbolReport]) -> list[dict[str, Any]]:
    return [asdict(r) for r in reports]
