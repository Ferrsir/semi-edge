"""Frozen price-only candidate tape; pure, causal research inputs, never orders."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from semiedge.backtest import dip, swing
from semiedge.backtest.skill_follow import U80_ADDED, DailyPanel, prepare_daily
from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import validate_bar_frame
from semiedge.research import h6
from semiedge.strategy import core_exposure as core

START, END = date(2016, 1, 4), date(2026, 11, 13)
MEMBERS = ("core_exposure_v1", "dip_v1:S1", "trend_v1:T1")
FEATURES = (
    "spy_return20",
    "spy_sma200",
    "spy_vol20",
    "atr_fraction",
    "return20",
    "sma200",
    "relative20",
)
U16 = (
    "NVDA",
    "AMD",
    "INTC",
    "AVGO",
    "MRVL",
    "ANET",
    "TSM",
    "ASML",
    "MU",
    "AMAT",
    "LRCX",
    "KLAC",
    "CDNS",
    "SNPS",
    "VRT",
    "SMCI",
)
U80 = U16 + U80_ADDED
SYMBOLS = tuple(sorted(set(U80) | set(core.SYMBOLS) | {"SMH"}))


def digest(value: object) -> str:
    def clock(item: object) -> str:
        if isinstance(item, datetime):
            return item.astimezone(UTC).isoformat()
        if isinstance(item, date):
            return item.isoformat()
        raise TypeError("unsupported evidence type")

    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False, default=clock
        ).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Candidate:
    member: str
    symbol: str
    index: int
    session: date
    close: float
    atr: float
    stop: float
    target: float | None
    rank: float
    values: tuple[float, ...] | None
    decision_at: datetime
    information_start: datetime

    def __post_init__(self) -> None:
        universe = (
            core.SYMBOLS if self.member == MEMBERS[0] else U16 if self.member == MEMBERS[1] else U80
        )
        if self.member not in MEMBERS or self.symbol not in universe:
            raise ValueError("unknown price-collection member/security identity")
        if (self.member == MEMBERS[0]) != (self.target is not None):
            raise ValueError("native target differs from member contract")
        if (
            type(self.index) is not int
            or self.index < 0
            or not all(math.isfinite(v) for v in (self.close, self.atr, self.stop, self.rank))
            or self.close <= 0
            or self.atr <= 0
        ):
            raise ValueError("invalid causal candidate levels")
        if self.target is not None and (
            not math.isfinite(self.target) or self.target <= self.close
        ):
            raise ValueError("invalid native target")
        if self.values is not None and (
            len(self.values) != len(FEATURES) or not all(math.isfinite(v) for v in self.values)
        ):
            raise ValueError("invalid common feature vector")
        cal = TradingCalendar("XNYS")
        if (
            self.decision_at != cal.session_close(self.session) + timedelta(minutes=15)
            or self.information_start.tzinfo is None
            or self.information_start > self.decision_at
        ):
            raise ValueError("invalid source decision/information clock")

    @property
    def event_id(self) -> str:
        return digest(["price_collection_v1", self.member, self.symbol, self.decision_at])


@dataclass
class Prepared:
    sessions: list[date]
    frames: dict[str, pd.DataFrame]
    daily: DailyPanel
    dip_panel: dip.Panel
    trend_book: swing.Book
    core_features: dict[str, pd.DataFrame]
    candidates: tuple[Candidate, ...]
    validation: dict[str, dict[str, int]]


def _features(
    frame: pd.DataFrame, spy: pd.DataFrame, i: int, volatility: float
) -> tuple[float, ...] | None:
    own, market = frame["close"].to_numpy(), spy["close"].to_numpy()
    if (
        i < 199
        or not np.isfinite(own[i - 199 : i + 1]).all()
        or not np.isfinite(market[i - 199 : i + 1]).all()
    ):
        return None
    current, benchmark = float(own[i]), float(market[i])
    own20, spy20 = current / own[i - 20] - 1, benchmark / market[i - 20] - 1
    values = (
        float(spy20),
        benchmark / float(market[i - 199 : i + 1].mean()) - 1,
        float(np.std(np.diff(np.log(market[i - 20 : i + 1])), ddof=1)),
        volatility / current,
        float(own20),
        current / float(own[i - 199 : i + 1].mean()) - 1,
        float(own20 - spy20),
    )
    return values if all(math.isfinite(v) for v in values) else None


def prepare(frames: Mapping[str, pd.DataFrame], *, end: date = END) -> Prepared:
    """Clean and align the fixed source inventory; future rows are cut before indicators."""
    if not START <= end <= END or set(frames) != set(SYMBOLS):
        raise ValueError("complete frozen source inventory and sample required")
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(START, end)
    index = pd.DatetimeIndex(sessions, name="session", dtype="datetime64[ns]")
    clean, validation = {}, {}
    for symbol in SYMBOLS:
        validate_bar_frame(frames[symbol], symbol=symbol)
        cut = frames[symbol].loc[START.isoformat() : end.isoformat()]
        bars, audit = h6.clean(cut, sessions)
        clean[symbol] = pd.DataFrame({k: getattr(bars, k) for k in h6.FIELDS}, index=index)
        validation[symbol] = {
            k: int(getattr(audit, k))
            for k in ("off_calendar", "duplicate_dates", "placeholder", "invalid", "missing")
        }
    daily = prepare_daily(clean, SYMBOLS, end=end, calendar=cal)
    dips = dip.prepare_panel(clean, tradable=U16, benchmark="SMH", end=end)
    trend = swing.build(daily, U80, "QQQ", "T1")
    core_frames = {s: core.daily_features(clean[s], sessions) for s in core.SYMBOLS}
    candidates = []

    def add(  # noqa: PLR0917 - explicit native levels keep source conventions visible
        member: str,
        symbol: str,
        i: int,
        close: float,
        volatility: float,
        stop: float,
        target: float | None,
        rank: float,
    ) -> None:
        candidates.append(
            Candidate(
                member,
                symbol,
                i,
                sessions[i],
                close,
                volatility,
                stop,
                target,
                rank,
                _features(clean[symbol], clean["SPY"], i, volatility),
                cal.session_close(sessions[i]) + timedelta(minutes=15),
                cal.session_open(sessions[0]),
            )
        )

    for i, day in enumerate(sessions):
        for rank, symbol in enumerate(core.SYMBOLS, 1):
            signal = core.signal(symbol, day, core_frames[symbol].iloc[i])
            if signal.eligible:
                if signal.close is None or signal.atr14 is None:
                    raise ValueError("eligible core signal lacks native levels")
                close, a = float(signal.close), float(signal.atr14)
                add(MEMBERS[0], symbol, i, close, a, close - 3 * a, close + 10 * a, float(rank))
        for dip_signal in dip.signals_at(dips, "S1", i):
            add(
                MEMBERS[1],
                dip_signal.symbol,
                i,
                dip_signal.close,
                float(dips.atr14[dip_signal.symbol][i]),
                dip_signal.stop,
                None,
                dip_signal.score,
            )
        for symbol in U80:
            if trend.entry[symbol][i]:
                close, a = float(daily.c[symbol][i]), float(daily.atr[symbol][i])
                add(
                    MEMBERS[2],
                    symbol,
                    i,
                    close,
                    a,
                    close - 3 * a,
                    None,
                    float(trend.score[symbol][i]),
                )
    candidates.sort(key=lambda c: (c.decision_at, MEMBERS.index(c.member), c.rank, c.symbol))
    return Prepared(sessions, clean, daily, dips, trend, core_frames, tuple(candidates), validation)


def candidate_payload(candidate: Candidate) -> dict[str, Any]:
    from dataclasses import asdict  # noqa: PLC0415

    return {"event_id": candidate.event_id, **asdict(candidate)}
