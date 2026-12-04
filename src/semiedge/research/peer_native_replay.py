"""Pure native peer execution and isolated counterfactual labels. No market I/O."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from semiedge.backtest.core_exposure import BaselineReplay, Entry, entry_cap
from semiedge.config.models import CostSettings, RiskLimits
from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6, peer_earnings_engine, peer_filter
from semiedge.research.peer_earnings import assess
from semiedge.research.peer_native_inputs import NativeOpportunity, NativePopulation, prepare
from semiedge.risk.manager import RiskManager
from semiedge.risk.sizing import propose_position_size
from semiedge.risk.types import EarningsInfo, EntryProposal, HaltKind, PortfolioView, PositionView
from semiedge.safety.modes import TradingMode


def validate_settings(risk: RiskLimits, costs: CostSettings) -> None:
    risk = RiskLimits.model_validate_json(risk.model_dump_json())
    costs = CostSettings.model_validate_json(costs.model_dump_json())
    expected = (0.01, 0.25, 0.75, 3, 0.01, 0.05, 3, True, False, False, False, False)
    actual = (
        risk.max_risk_per_trade_pct,
        risk.max_position_pct,
        risk.max_gross_exposure_pct,
        risk.max_positions,
        risk.daily_loss_halt_pct,
        risk.drawdown_halt_pct,
        risk.earnings_blackout_sessions,
        risk.require_verified_earnings_data,
        risk.allow_leverage,
        risk.allow_short_selling,
        risk.allow_options,
        risk.allow_extended_hours,
    )
    if actual != expected:
        raise ValueError("native replay requires the exact unchanged 5k profile")
    if costs.slippage_bps not in (10, 20) or any(
        (costs.commission_per_order, costs.commission_per_share, costs.sell_fee_rate)
    ):
        raise ValueError("native costs require 10/20bps and zero fixed fees")


def rows_at(bars: Mapping[str, h6.Bars], i: int) -> dict[str, pd.Series[float]]:
    return {s: pd.Series({k: float(getattr(b, k)[i]) for k in h6.FIELDS}) for s, b in bars.items()}


def atr_at(b: h6.Bars, i: int) -> float | None:
    if i < 14:
        return None
    previous, high, low = b.close[i - 14 : i], b.high[i - 13 : i + 1], b.low[i - 13 : i + 1]
    values = np.maximum.reduce((high - low, abs(high - previous), abs(low - previous)))
    return float(values.mean()) if np.isfinite(values).all() else None


class NativeAccountingUnavailableError(ValueError):
    """A held path is unknown; never turn it into a missing/zero-return trade."""


class _SourceCalendar:
    def __init__(self, calendar: TradingCalendar) -> None:
        self.calendar = calendar
        self.current: dict[str, NativeOpportunity] = {}

    def next_earnings(self, symbol: str, as_of: date) -> EarningsInfo:
        opportunity = self.current.get(symbol)
        if opportunity is None or assess(opportunity.observation).reaction_session != as_of:
            return EarningsInfo(symbol, None, False, "missing_native_calendar")
        day = opportunity.observation.peer_calendar.next_report_at.astimezone(
            ZoneInfo("America/New_York")
        ).date()
        while not self.calendar.is_session(day):
            day += timedelta(days=1)
        return EarningsInfo(symbol, day, True, "supplied_verified_peer_calendar")


class _NativeAccount(BaselineReplay):
    """Baseline fill primitives with earnings-specific causal signals and time exits."""

    def __init__(
        self,
        opportunities: Sequence[NativeOpportunity],
        selected_ids: Sequence[str],
        risk: RiskLimits,
        costs: CostSettings,
    ) -> None:
        validate_settings(risk, costs)
        cal = TradingCalendar("XNYS")
        super().__init__(risk, costs, cal)
        self.opportunities = {o.decision.event_id: o for o in opportunities}
        if len(self.opportunities) != len(opportunities):
            raise ValueError("duplicate native opportunity")
        self.selected = frozenset(selected_ids)
        if (
            len(self.selected) != len(selected_ids)
            or not self.selected <= self.opportunities.keys()
        ):
            raise ValueError("unknown or duplicate native selection")
        self.earnings = _SourceCalendar(cal)
        self.manager = RiskManager(
            risk,
            calendar=cal,
            earnings=self.earnings,
            tradable_symbols=frozenset(o.symbol for o in opportunities),
        )
        self.pending_ids: dict[str, str] = {}
        self.active_ids: dict[str, str] = {}
        self.decision_ids: dict[str, str] = {}
        self.current_atr: dict[str, float | None] = {}

    def event(self, day: date, symbol: str, reason: str, **detail: object) -> None:
        event_id = (
            self.active_ids.get(symbol)
            or self.pending_ids.get(symbol)
            or self.decision_ids.get(symbol)
        )
        if detail.get("side") == "buy":
            event_id = self.pending_ids[symbol]
            self.active_ids[symbol] = event_id
        elif detail.get("side") == "sell":
            event_id = self.active_ids.pop(symbol)
        elif reason in ("risk_rejected", "gross_capacity", "held_overlap", "pending_overlap"):
            event_id = self.decision_ids.get(symbol)
        super().event(day, symbol, reason, **detail)
        event = self.events[-1]
        event["event_id"] = event_id
        if detail.get("side") in ("buy", "sell"):
            sign = 1 if detail["side"] == "buy" else -1
            raw = event["price"] / (1 + sign * self.costs.slippage_bps / 10_000)
            event["slippage_cost"] = event["qty"] * abs(event["price"] - raw)
            event["clock"] = (
                "open"
                if sign == 1 or reason.endswith("_gap") or reason == "entry_through_level"
                else "close"
                if reason == "time_exit"
                else "intrabar"
            )

    def step(
        self,
        day: date,
        rows: dict[str, pd.Series[float]],
        atr: dict[str, float | None],
        expense: float,
    ) -> None:
        if not math.isfinite(expense) or expense < 0 or expense > self.cash:
            raise ValueError("invalid or unfunded data expense")
        required = set(self.positions) | {entry.proposal.symbol for entry in self.entries}
        if any(not np.isfinite(rows[s].to_numpy()).all() for s in required):
            raise NativeAccountingUnavailableError(
                "held or entry bar missing: native accounting unavailable"
            )
        self.cash -= expense
        self.open_session(day, rows)
        self.pending_ids = {}
        for symbol in tuple(self.positions):
            opportunity = self.opportunities[self.active_ids[symbol]]
            if day >= assess(opportunity.observation).exit_session:
                self.sell(symbol, day, float(rows[symbol]["close"]), "time_exit")
        self.current_atr = atr
        self.close_session(day, rows, decide=True)

    def close_session(self, day: date, rows: dict[str, pd.Series[float]], *, decide: bool) -> None:
        for symbol, position in self.positions.items():
            position.mark = float(rows[symbol]["close"])
        gross = sum(p.qty * p.mark for p in self.positions.values())
        equity = self.cash + gross
        if not math.isfinite(equity) or equity <= 0 or self.cash < 0:
            raise ValueError("invalid native account arithmetic")
        self.peak = max(self.peak, equity)
        portfolio = PortfolioView(
            TradingMode.BACKTEST,
            self.calendar.session_close(day) + timedelta(minutes=15),
            day,
            equity,
            self.previous_equity,
            self.peak,
            self.cash,
            tuple(PositionView(s, p.qty, p.price, p.mark) for s, p in self.positions.items()),
            (),
            self.latched,
        )
        halts = self.manager.entry_halts(portfolio)
        for halt in halts:
            if halt.kind not in {h.kind for h in self.latched}:
                self.event(day, "ACCOUNT", halt.reason)
        self.latched = tuple(h for h in halts if h.kind is HaltKind.DRAWDOWN)[:1]
        portfolio = replace(portfolio, halts=self.latched)
        self.curve.append(
            {
                "session": day.isoformat(),
                "equity": equity,
                "cash": self.cash,
                "gross": gross,
                "gross_fraction": gross / equity,
            }
        )
        proposals = self.update_signals(day, rows, equity, decide=decide)
        self.stage_entries(day, portfolio, proposals, gross)
        self.previous_equity = equity

    def update_signals(
        self,
        day: date,
        rows: dict[str, pd.Series[float]],
        equity: float,
        *,
        decide: bool,
    ) -> list[EntryProposal]:
        for symbol, held in self.positions.items():
            atr = self.current_atr[symbol]
            if atr is not None:
                held.stop = max(held.stop, float(rows[symbol]["close"]) - 3 * atr)
            else:
                self.event(day, symbol, "atr_undefined")
        selected = (
            sorted(
                (
                    o
                    for key, o in self.opportunities.items()
                    if key in self.selected and assess(o.observation).reaction_session == day
                ),
                key=lambda o: o.symbol,
            )
            if decide
            else []
        )
        self.earnings.current = {o.symbol: o for o in selected}
        self.decision_ids = {o.symbol: o.decision.event_id for o in selected}
        eligible = []
        reserved = {entry.proposal.symbol for entry in self.entries}
        for opportunity in selected:
            if opportunity.symbol in self.positions:
                self.event(day, opportunity.symbol, "held_overlap")
            elif opportunity.symbol in reserved:
                self.event(day, opportunity.symbol, "pending_overlap")
            else:
                eligible.append(opportunity)
                reserved.add(opportunity.symbol)
        return [self._proposal(o, rank, day, equity) for rank, o in enumerate(eligible, 1)]

    def _proposal(self, o: NativeOpportunity, rank: int, day: date, equity: float) -> EntryProposal:
        stop, target = o.close - 3 * o.atr, o.close + 10 * o.atr
        size = propose_position_size(
            equity,
            o.close,
            stop,
            max_risk_per_trade_pct=self.risk.max_risk_per_trade_pct,
            max_position_pct=self.risk.max_position_pct,
        )
        return EntryProposal(
            o.symbol,
            day,
            day,
            "peer_earnings_v1",
            "1",
            rank,
            0.0,
            o.close,
            o.atr,
            stop,
            target,
            size.shares,
        )

    def stage_entries(
        self,
        day: date,
        portfolio: PortfolioView,
        proposals: list[EntryProposal],
        gross: float,
    ) -> None:
        if self.entries:
            raise ValueError("pending entries must expire before a new decision")
        remaining = min(self.cash, self.risk.max_gross_exposure_pct * portfolio.equity - gross)
        for decision in self.manager.evaluate_entries(proposals, portfolio):
            p, qty = decision.proposal, decision.approved_shares
            if not decision.approved:
                self.event(day, p.symbol, "risk_rejected", reasons=decision.reasons)
                continue
            budget = self.risk.max_risk_per_trade_pct * portfolio.equity
            if remaining <= 0:
                self.event(day, p.symbol, "gross_capacity")
                continue
            cap = entry_cap(
                qty, p.stop, budget, self.risk.max_position_pct * portfolio.equity, remaining
            )
            if cap <= p.stop:
                self.event(day, p.symbol, "gross_capacity")
                continue
            self.entries.append(Entry(p, qty, cap, budget))
            self.pending_ids[p.symbol] = self.decision_ids[p.symbol]
            remaining -= qty * cap


def run_account(
    population: NativePopulation,
    selected_ids: Sequence[str],
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
    *,
    account_sessions: Sequence[date],
    risk: RiskLimits,
    costs: CostSettings,
    expenses: Sequence[float],
) -> _NativeAccount:
    cal = TradingCalendar("XNYS")
    if not sessions or sessions != cal.sessions_in_range(sessions[0], sessions[-1]):
        raise ValueError("native calendar must be complete")
    days = list(account_sessions)
    if (
        not days
        or days != cal.sessions_in_range(days[0], days[-1])
        or not set(days) <= set(sessions)
    ):
        raise ValueError("account calendar must be a complete subset of source sessions")
    if len(expenses) != len(days):
        raise ValueError("complete expense schedule required")
    peer_earnings_engine._validate_bars(bars, len(sessions))
    _validate_population(population, bars, sessions)
    account = _NativeAccount(population.opportunities, selected_ids, risk, costs)
    if any(
        not days[0] <= assess(account.opportunities[key].observation).reaction_session <= days[-1]
        for key in selected_ids
    ):
        raise ValueError("selected native decision outside account interval")
    indices = {day: i for i, day in enumerate(sessions)}
    for day, expense in zip(days, expenses, strict=True):
        i = indices[day]
        account.step(day, rows_at(bars, i), {s: atr_at(b, i) for s, b in bars.items()}, expense)
    return account


def _validate_population(
    population: NativePopulation,
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
) -> None:
    validated = [
        peer_earnings_engine.Candidate(
            type(c.observation).model_validate_json(c.observation.model_dump_json()),
            c.receipt_usable,
        )
        for c in population.candidates
    ]
    expected = prepare(validated, bars, sessions)
    if expected != population:
        raise ValueError(
            "native population differs from causal source features, clocks or selection"
        )


@dataclass(frozen=True)
class NativeLabel:
    event_id: str
    disposition: str
    label: peer_filter.Labelled | None
    net_return: float | None
    reasons: tuple[str, ...] = ()
    scope: str = "isolated_executable_counterfactual"

    def __post_init__(self) -> None:
        if self.scope != "isolated_executable_counterfactual":
            raise ValueError("native labels cannot claim realized shared-account fills")
        if self.disposition == "completed":
            if (
                self.label is None
                or self.net_return is None
                or not math.isfinite(self.net_return)
                or self.net_return < -1
                or self.label.decision.event_id != self.event_id
                or self.label.profitable != (self.net_return > 0)
            ):
                raise ValueError(
                    "completed native label requires matching finite execution evidence"
                )
        elif self.label is not None or self.net_return is not None:
            raise ValueError("unfilled/incomplete native outcomes must remain unlabeled")


def isolated_labels(
    population: NativePopulation,
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
    risk: RiskLimits,
    costs: CostSettings,
) -> tuple[NativeLabel, ...]:
    labels = []
    cal = TradingCalendar("XNYS")
    for o in population.opportunities:
        a = assess(o.observation)
        days = cal.sessions_in_range(a.reaction_session, min(a.exit_session, sessions[-1]))
        try:
            account = run_account(
                population,
                [o.decision.event_id],
                bars,
                sessions,
                account_sessions=days,
                risk=risk,
                costs=costs,
                expenses=[0.0] * len(days),
            )
        except NativeAccountingUnavailableError:
            labels.append(NativeLabel(o.decision.event_id, "missing_outcome", None, None))
            continue
        closed = [e for e in account.events if e.get("side") == "sell"]
        if not closed:
            status = (
                "incomplete"
                if account.positions or account.entries
                else (
                    "risk_rejected"
                    if any(e["reason"] == "risk_rejected" for e in account.events)
                    else "unfilled"
                )
            )
            reasons = tuple(e["reason"] for e in account.events)
            labels.append(NativeLabel(o.decision.event_id, status, None, None, reasons))
            continue
        exit_day = date.fromisoformat(closed[-1]["session"])
        ended = cal.session_close(exit_day)
        net = account.cash / 5000.0 - 1
        label = peer_filter.Labelled(o.decision, ended, ended + timedelta(minutes=15), net > 0)
        labels.append(NativeLabel(o.decision.event_id, "completed", label, net))
    return tuple(labels)
