"""Native account curves and explicit benchmark unavailability; never market I/O."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import pandas as pd

from semiedge.backtest.core_exposure import BaselineReplay
from semiedge.config.models import CostSettings, RiskLimits
from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6, peer_earnings_engine
from semiedge.research import peer_meta_evaluation as meta
from semiedge.research.peer_filter import Labelled
from semiedge.research.peer_native_inputs import NativePopulation
from semiedge.research.peer_native_replay import run_account, validate_settings
from semiedge.strategy.core_exposure import SYMBOLS, daily_features


def _curve(
    account: BaselineReplay,
    context: meta.ComparisonContext,
    selected: tuple[str, ...],
) -> meta.AccountCurve:
    costs = []
    for day in context.sessions:
        daily = 0.0
        for e in account.events:
            if e["session"] == day.isoformat() and e.get("side") in ("buy", "sell"):
                sign = 1 if e["side"] == "buy" else -1
                raw = e["price"] / (1 + sign * account.costs.slippage_bps / 10_000)
                daily += abs(e["price"] - raw) * e["qty"] + e["fee"]
        costs.append(daily)
    return meta.AccountCurve(
        context=context,
        selected_event_ids=selected,
        equity=(5000.0, *(float(r["equity"]) for r in account.curve)),
        gross_exposure=tuple(float(r["gross_fraction"]) for r in account.curve),
        transaction_costs=tuple(costs),
        data_expense=context.daily_data_expense,
    )


def etf_curve(
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
    context: meta.ComparisonContext,
    *,
    risk: RiskLimits,
    costs: CostSettings,
) -> meta.AccountCurve:
    validate_settings(risk, costs)
    peer_earnings_engine._validate_bars(bars, len(sessions))
    features = {}
    for symbol in SYMBOLS:
        if symbol not in bars:
            raise ValueError("ETF replay requires genuine SPY/QQQ/IWM source bars")
        b = bars[symbol]
        frame = pd.DataFrame(
            {k: getattr(b, k) for k in h6.FIELDS},
            index=pd.DatetimeIndex(sessions, name="session", dtype="datetime64[ns]"),
        )
        features[symbol] = daily_features(frame, sessions)
    account = BaselineReplay(risk, costs, TradingCalendar("XNYS"))
    for day, debit in zip(context.sessions, context.daily_data_expense, strict=True):
        if debit > account.cash:
            raise ValueError("ETF data expense cannot be funded")
        account.cash -= debit
        rows = {s: cast("pd.Series[float]", f.loc[pd.Timestamp(day)]) for s, f in features.items()}
        if any(not math.isfinite(float(rows[s]["close"])) for s in account.positions):
            raise ValueError("ETF held mark missing")
        account.open_session(day, rows)
        account.close_session(day, rows, decide=day < context.sessions[-1])
    return _curve(account, context, ())


def cash_curve(context: meta.ComparisonContext) -> meta.AccountCurve:
    n = len(context.sessions)
    return meta.AccountCurve(
        context=context,
        equity=(5000.0,) * (n + 1),
        gross_exposure=(0.0,) * n,
        transaction_costs=(0.0,) * n,
        data_expense=(0.0,) * n,
    )


def smh_curve(
    reference: BaselineReplay,
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
    context: meta.ComparisonContext,
    *,
    risk: RiskLimits,
    costs: CostSettings,
) -> tuple[meta.AccountCurve | None, str | None]:
    """Shadow known open/close intervals; ambiguous intrabar clocks never get invented."""
    validate_settings(risk, costs)
    fills = [e for e in reference.events if e.get("side") in ("buy", "sell")]
    if any(e.get("clock") not in ("open", "close") for e in fills):
        return None, "smh_intrabar_exit_clock_unknown"
    if "SMH" not in bars:
        return None, "smh_source_missing"
    account = _SmhShadow(context, risk, costs)
    idx = {d: i for i, d in enumerate(sessions)}
    for day, debit in zip(context.sessions, context.daily_data_expense, strict=True):
        i = idx[day]
        opening, close = float(bars["SMH"].open[i]), float(bars["SMH"].close[i])
        day_fills = [e for e in fills if e["session"] == day.isoformat()]
        reason = account.step(day_fills, opening, close, debit)
        if reason:
            return None, reason
    return account.curve(), None


class _SmhShadow:
    def __init__(self, context: meta.ComparisonContext, risk: RiskLimits, costs: CostSettings):
        self.context, self.risk, self.costs = context, risk, costs
        self.cash = self.peak = self.previous = 5000.0
        self.lots: dict[str, int] = {}
        self.halted = self.daily_halt = False
        self.equity = [5000.0]
        self.exposure: list[float] = []
        self.cost: list[float] = []

    def step(
        self, fills: list[dict[str, Any]], opening: float, close: float, debit: float
    ) -> str | None:
        if debit > self.cash:
            return "smh_data_expense_unfunded"
        self.cash -= debit
        if (fills or self.lots) and not all(math.isfinite(x) and x > 0 for x in (opening, close)):
            return "smh_bar_missing"
        expense = 0.0
        for fill in fills:
            raw = opening if fill["clock"] == "open" else close
            reason, slip = self.fill(fill, raw)
            if reason:
                return reason
            expense += slip
        gross = sum(self.lots.values()) * close if self.lots else 0.0
        equity = self.cash + gross
        if not math.isfinite(equity) or equity <= 0:
            return "smh_invalid_equity"
        self.peak = max(self.peak, equity)
        self.halted |= equity / self.peak - 1 <= -self.risk.drawdown_halt_pct
        self.daily_halt = equity / self.previous - 1 <= -self.risk.daily_loss_halt_pct
        self.previous = equity
        self.equity.append(equity)
        self.exposure.append(gross / equity)
        self.cost.append(expense)
        return None

    def fill(self, fill: dict[str, Any], raw: float) -> tuple[str | None, float]:
        slip = self.costs.slippage_bps / 10_000
        key = fill["event_id"]
        if fill["side"] == "sell":
            if key not in self.lots:
                return "smh_unmatched_exit", 0.0
            qty = self.lots.pop(key)
            self.cash += qty * raw * (1 - slip)
            return None, qty * raw * slip
        if self.halted or self.daily_halt:
            return "smh_matching_blocked_by_risk_halt", 0.0
        target = fill["qty"] * fill["price"]
        gross = sum(self.lots.values()) * raw
        equity = self.cash + gross
        capacity = min(
            self.cash,
            self.risk.max_position_pct * equity - gross,
            self.risk.max_gross_exposure_pct * equity - gross,
        )
        if target > capacity + 1e-8:
            return "smh_matching_exceeds_unchanged_capital_or_position_cap", 0.0
        qty = math.floor(target / (raw * (1 + slip)))
        if qty < 1 or key in self.lots:
            return "smh_matching_unfillable", 0.0
        self.lots[key] = qty
        self.cash -= qty * raw * (1 + slip)
        return None, qty * raw * slip

    def curve(self) -> meta.AccountCurve:
        return meta.AccountCurve(
            context=self.context,
            equity=tuple(self.equity),
            gross_exposure=tuple(self.exposure),
            transaction_costs=tuple(self.cost),
            data_expense=self.context.daily_data_expense,
        )


def replay_comparison(
    population: NativePopulation,
    selection: Mapping[str, Any],
    context: meta.ComparisonContext,
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
    *,
    labels: Sequence[Labelled],
    risk: RiskLimits,
    costs: CostSettings,
) -> dict[str, Any]:
    """Emit matched native accounting, or retained partial diagnostics without a result."""
    _bind(population, selection, context, costs)
    meta.validate_training_evidence(
        selection,
        population.decisions,
        labels,
        source_population_sha256=population.source_population_sha256,
        feature_exclusions=population.feature_exclusions,
    )
    curves = {"cash": cash_curve(context)}
    audits, unavailable = {}, {}
    reference = None
    for arm in ("unfiltered", "rules", "sector", "logistic"):
        selected = tuple(selection["selected_ids"][arm])
        account = run_account(
            population,
            selected,
            bars,
            sessions,
            account_sessions=context.sessions,
            risk=risk,
            costs=costs,
            expenses=context.daily_data_expense,
        )
        curves[arm] = _curve(account, context, selected)
        audits[arm] = {"events": account.events, "pending": tuple(account.pending_ids.values())}
        if arm == "unfiltered":
            reference = account
    curves["etf_replay"] = etf_curve(bars, sessions, context, risk=risk, costs=costs)
    assert reference is not None  # noqa: S101 - four required arms above
    matched, reason = smh_curve(reference, bars, sessions, context, risk=risk, costs=costs)
    if matched is None:
        unavailable["smh"] = reason
    else:
        curves["smh"] = matched
    report = (
        meta.assemble_report(
            selection,
            curves,
            decisions=population.decisions,
            labels=labels,
            source_population_sha256=population.source_population_sha256,
            feature_exclusions=population.feature_exclusions,
        )
        if not unavailable
        else None
    )
    return {
        "report": report,
        "curves": curves,
        "audit": audits,
        "population_dispositions": population.dispositions,
        "unavailable": unavailable,
        "note": "synthetic-testable accounting only; real source/label review still required",
    }


def _bind(
    population: NativePopulation,
    selection: Mapping[str, Any],
    context: meta.ComparisonContext,
    costs: CostSettings,
) -> None:
    meta._validate_selection(selection)
    if population.source_population_sha256 != selection["source_population_sha256"]:
        raise ValueError("native full source population differs from model evidence")
    if not selection["reportable"] or context.selection_sha256 != selection["selection_sha256"]:
        raise ValueError("native replay requires reportable exact selection binding")
    if costs.slippage_bps != context.transaction_cost_bps:
        raise ValueError("native cost context mismatch")
    start, end = (
        datetime.fromisoformat(selection["start"]),
        datetime.fromisoformat(selection["end"]),
    )
    expected = tuple(
        TradingCalendar("XNYS").sessions_in_range(
            start.astimezone(ZoneInfo("America/New_York")).date(),
            end.astimezone(ZoneInfo("America/New_York")).date() - timedelta(days=1),
        )
    )
    if context.sessions != expected:
        raise ValueError("native account context does not cover the complete evaluation period")
    rows = [
        {
            "event_id": r.event_id,
            "strategy": r.strategy,
            "decision_at": r.decision_at.astimezone(UTC).isoformat(),
            "information_start": r.information_start.astimezone(UTC).isoformat(),
            "features_available_at": r.features_available_at.astimezone(UTC).isoformat(),
            "values": r.values,
        }
        for r in sorted(population.decisions, key=lambda r: (r.decision_at, r.event_id))
        if start <= r.decision_at < end
    ]
    if meta._digest(rows) != selection["decision_population_sha256"]:
        raise ValueError("native source population differs from the shared features")
    if context.decision_population_sha256 != selection["decision_population_sha256"]:
        raise ValueError("native population context mismatch")
    exclusions = [
        {
            "event_id": r.event_id,
            "decision_at": r.decision_at.astimezone(UTC).isoformat(),
            "reason": r.reason,
        }
        for r in population.feature_exclusions
        if start <= r.decision_at < end
    ]

    def key(row: Mapping[str, Any]) -> tuple[str, str]:
        return row["decision_at"], row["event_id"]

    if sorted(exclusions, key=key) != sorted(selection["common_feature_exclusions"], key=key):
        raise ValueError("native common exclusion audit differs from model population")
