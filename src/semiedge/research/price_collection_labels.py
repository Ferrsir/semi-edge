"""Mechanical native counterfactuals and a causal shadow tape, never risk admission."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, cast

import numpy as np

from semiedge.backtest import dip, swing
from semiedge.backtest.core_exposure import entry_cap
from semiedge.data.calendar import TradingCalendar
from semiedge.research.price_collection import (
    MEMBERS,
    SYMBOLS,
    Candidate,
    Prepared,
    candidate_payload,
    digest,
    prepare,
)
from semiedge.risk.sizing import propose_position_size


@dataclass(frozen=True)
class NativeOutcome:
    event_id: str
    status: str
    reason: str
    observed_at: datetime
    entry_index: int | None = None
    exit_index: int | None = None
    quantity: int | None = None
    entry_raw: float | None = None
    exit_raw: float | None = None
    entry_fill: float | None = None
    exit_fill: float | None = None
    gross_pnl: float | None = None
    slippage: float | None = None
    fees: float | None = None
    net_pnl: float | None = None
    profitable: bool | None = None
    label_available_at: datetime | None = None
    cap: float | None = None

    def __post_init__(self) -> None:
        if self.status not in ("completed", "unfillable", "unscorable", "censored"):
            raise ValueError("unknown native outcome disposition")
        if self.observed_at.tzinfo is None:
            raise ValueError("outcome observation must have an aware clock")
        if self.status == "completed":
            numbers = (
                self.entry_raw,
                self.exit_raw,
                self.entry_fill,
                self.exit_fill,
                self.gross_pnl,
                self.slippage,
                self.fees,
                self.net_pnl,
            )
            if (
                any(v is None or not math.isfinite(v) for v in numbers)
                or self.quantity is None
                or self.quantity < 1
                or self.entry_index is None
                or self.exit_index is None
                or self.exit_index < self.entry_index
                or self.label_available_at != self.observed_at
            ):
                raise ValueError(
                    "completed counterfactual needs finite reconciled cashflows/clocks"
                )
            _, _, entry, exit_fill, gross, slip, fee, net = cast("tuple[float, ...]", numbers)
            if (
                not math.isclose(gross - slip - fee, net, abs_tol=1e-8)
                or not math.isclose(self.quantity * (exit_fill - entry), net, abs_tol=1e-8)
                or self.profitable is not (net > 0)
            ):
                raise ValueError("native costs or class do not reconcile")
        elif (
            self.profitable is not None
            or self.label_available_at is not None
            or self.net_pnl is not None
        ):
            raise ValueError("incomplete or unfilled outcomes cannot become labels")


def _valid(p: Prepared, symbol: str, index: int) -> bool:
    return bool(np.isfinite(p.frames[symbol].iloc[index].to_numpy()).all())


def _clock(p: Prepared, index: int) -> datetime:
    return TradingCalendar("XNYS").session_close(p.sessions[index]) + timedelta(minutes=15)


def _core_exit(p: Prepared, c: Candidate, first: int, fill: float) -> tuple[int, float, str] | None:
    target = c.target
    if target is None:
        raise ValueError("core target is required")
    stop, pending = c.stop, "entry_through_level" if fill <= c.stop or fill >= target else None
    for i in range(first, len(p.sessions)):
        if not _valid(p, c.symbol, i):
            return i, math.nan, "missing_held_bar"
        row = p.core_features[c.symbol].iloc[i]
        opening, high, low, close = (float(row[k]) for k in ("open", "high", "low", "close"))
        if i > first and pending:
            return i, opening, pending
        if pending:
            continue
        if i > first and (opening <= stop or opening >= target):
            return i, opening, "stop_gap" if opening <= stop else "target_gap"
        if low <= stop:
            return i, stop, "stop"
        if high >= target:
            return i, target, "target"
        if not math.isfinite(float(row["sma200"])) or close <= row["sma200"]:
            pending = "trend_exit"
        if math.isfinite(float(row["atr14"])):
            stop = max(stop, close - 3 * float(row["atr14"]))
    return None


def _stock_exit(
    p: Prepared, c: Candidate, first: int, fill: float, quantity: int
) -> tuple[int, float, str] | None:
    dip_position = dip._Open(c.symbol, c.index, first, fill, c.stop, quantity, c.close - c.stop)
    trend_position = swing._Pos(c.symbol, first, fill, c.stop, c.close - c.stop, quantity)
    for i in range(first, len(p.sessions)):
        if not _valid(p, c.symbol, i):
            return i, math.nan, "missing_held_bar"
        if c.member == MEMBERS[1]:
            result = dip._open_exit(p.dip_panel, dip_position, i) if i > first else None
            result = result or dip._day(p.dip_panel, dip_position, i)
        else:
            result = swing._at_open(p.daily, trend_position, i) if i > first else None
            result = result or swing._in_day(p.daily, p.trend_book, trend_position, i)
        if result is not None:
            return i, float(result[1]), result[0]
    return None


def simulate(p: Prepared, c: Candidate, *, bps: int = 10) -> NativeOutcome:  # noqa: PLR0911 - one explicit disposition per refusal
    if bps not in (10, 20) or c not in p.candidates:
        raise ValueError("frozen costs and original source candidate required")
    first = c.index + 1
    if first >= len(p.sessions):
        return NativeOutcome(c.event_id, "censored", "unfillable_end_of_data", _clock(p, c.index))
    if c.stop <= 0:
        return NativeOutcome(c.event_id, "unfillable", "nonpositive_stop", c.decision_at)
    size = propose_position_size(
        5000.0, c.close, c.stop, max_risk_per_trade_pct=0.01, max_position_pct=0.25
    )
    q = size.shares
    if q == 0:
        return NativeOutcome(c.event_id, "unfillable", "zero_shares", c.decision_at)
    cap = entry_cap(q, c.stop, 50.0, 1250.0, 3750.0)
    if cap <= c.stop:
        return NativeOutcome(c.event_id, "unfillable", "capacity", c.decision_at)
    if not _valid(p, c.symbol, first):
        return NativeOutcome(c.event_id, "unscorable", "missing_entry_bar", _clock(p, first))
    raw = float(p.frames[c.symbol].iloc[first]["open"])
    fill = raw * (1 + bps / 10_000)
    if c.member != MEMBERS[0] and (raw <= c.stop or fill - c.stop < 0.0005 * fill):
        return NativeOutcome(c.event_id, "unfillable", "invalid_native_entry", _clock(p, first))
    if fill > cap:
        return NativeOutcome(c.event_id, "unfillable", "entry_over_risk_cap", _clock(p, first))
    done = (
        _core_exit(p, c, first, fill)
        if c.member == MEMBERS[0]
        else _stock_exit(p, c, first, fill, q)
    )
    if done is None:
        return NativeOutcome(
            c.event_id,
            "censored",
            "open_at_end_of_data",
            _clock(p, len(p.sessions) - 1),
            entry_index=first,
            quantity=q,
            cap=cap,
        )
    last, exit_raw, reason = done
    if not math.isfinite(exit_raw):
        return NativeOutcome(
            c.event_id,
            "unscorable",
            reason,
            _clock(p, last),
            entry_index=first,
            quantity=q,
            cap=cap,
        )
    sell = exit_raw * (1 - bps / 10_000)
    gross, cost, net = (
        q * (exit_raw - raw),
        q * ((fill - raw) + (exit_raw - sell)),
        q * (sell - fill),
    )
    clock = _clock(p, last)
    return NativeOutcome(
        c.event_id,
        "completed",
        reason,
        clock,
        first,
        last,
        q,
        raw,
        exit_raw,
        fill,
        sell,
        gross,
        cost,
        0.0,
        net,
        net > 0,
        clock,
        cap,
    )


def build_tape(
    p: Prepared, *, source_identities: Mapping[str, str], cost_artifact_sha256: str
) -> list[dict[str, Any]]:
    """Retain every raw trigger and causal native shadow suppression, with base-only labels."""
    rebuilt = prepare(p.frames, end=p.sessions[-1])
    if rebuilt.candidates != p.candidates:
        raise ValueError("prepared source candidate tape was altered")
    if set(source_identities) != set(SYMBOLS) or any(
        re.fullmatch(r"[0-9a-f]{64}", v) is None
        for v in (*source_identities.values(), cost_artifact_sha256)
    ):
        raise ValueError("complete source and cost artifact identities required")
    p = rebuilt
    free: dict[tuple[str, str], int] = {}
    unknown: dict[tuple[str, str], datetime] = {}
    tape = []
    for c in p.candidates:
        key = c.member, c.symbol
        row = {
            "candidate": candidate_payload(c),
            "research_earnings_waiver": c.member != MEMBERS[0],
            "feature_complete": c.values is not None,
            "symbol_source_sha256": source_identities[c.symbol],
            "source_bundle_sha256": digest(dict(source_identities)),
            "cost_artifact_sha256": cost_artifact_sha256,
            "stress_cost_artifact_sha256": digest(
                {"base": cost_artifact_sha256, "slippage_bps_per_side": 20, "fees": 0.0}
            ),
        }
        if key in unknown or c.index < free.get(key, 0):
            status = (
                "unknown_shadow"
                if key in unknown and c.decision_at >= unknown[key]
                else "native_overlap"
            )
            tape.append(
                {
                    **row,
                    "disposition": status,
                    "observed_at": c.decision_at,
                    "base": None,
                    "stress": None,
                }
            )
            continue
        base, stress = simulate(p, c), simulate(p, c, bps=20)
        row.update(
            disposition="admitted" if c.values is not None else "missing_common_features",
            observed_at=c.decision_at,
            base=asdict(base),
            stress=asdict(stress),
        )
        tape.append(row)
        if base.status == "completed":
            if base.exit_index is None:
                raise ValueError("completed native label lacks its exit clock")
            free[key] = base.exit_index + (1 if c.member == MEMBERS[1] else 0)
        elif base.status == "unscorable":
            unknown[key] = base.observed_at
        elif base.status == "censored":
            free[key] = len(p.sessions)
        else:
            free[key] = min(c.index + 1, len(p.sessions))
    return tape
