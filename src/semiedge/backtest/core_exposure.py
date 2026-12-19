"""Descriptive daily replay of the frozen baseline; not an alpha gate or a SIM service."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from datetime import date
from fractions import Fraction
from typing import Any, cast

import pandas as pd

from semiedge.backtest.costs import fill_cost
from semiedge.config.models import CostSettings, RiskLimits
from semiedge.data.calendar import TradingCalendar
from semiedge.risk.index_etfs import IndexEtfAwareEarnings
from semiedge.risk.manager import RiskManager, UnavailableEarningsCalendar
from semiedge.risk.sizing import propose_position_size
from semiedge.risk.types import EntryProposal, Halt, HaltKind, PortfolioView, PositionView
from semiedge.safety.modes import TradingMode
from semiedge.strategy.core_exposure import SYMBOLS, VERSION, daily_features, signal

FILL_CLOCKS = frozenset({"open", "intrabar", "close"})


@dataclass
class Position:
    qty: int
    price: float
    stop: float
    target: float
    mark: float
    entry_session: date
    exit_intent: str | None = None


@dataclass(frozen=True)
class Entry:
    proposal: EntryProposal
    qty: int
    limit: float
    budget: float


def entry_cap(qty: int, stop: float, budget: float, allocation: float, remaining: float) -> float:
    """Round down if necessary: binary-float division must never round above a ceiling."""
    if type(qty) is not int or qty <= 0:
        raise ValueError("entry quantity must be a positive int")
    if not all(math.isfinite(v) and v > 0 for v in (stop, budget, allocation, remaining)):
        raise ValueError("entry cap inputs must be positive and finite")
    cap = min(stop + budget / qty, allocation / qty, remaining / qty)
    while Fraction(qty) * (Fraction(cap) - Fraction(stop)) > Fraction(budget) or Fraction(
        qty
    ) * Fraction(cap) > min(Fraction(allocation), Fraction(remaining)):
        cap = math.nextafter(cap, 0.0)
    return cap


class BaselineReplay:
    """One in-memory research account. Exit intentions and drawdown halts persist in the run."""

    def __init__(self, risk: RiskLimits, costs: CostSettings, calendar: TradingCalendar) -> None:
        self.risk, self.costs, self.calendar = risk, costs, calendar
        self.cash = self.previous_equity = self.peak = 5000.0
        self.positions: dict[str, Position] = {}
        self.entries: list[Entry] = []
        self.latched: tuple[Halt, ...] = ()
        self.events: list[dict[str, Any]] = []
        self.curve: list[dict[str, Any]] = []
        self.manager = RiskManager(
            risk,
            calendar=calendar,
            earnings=IndexEtfAwareEarnings(UnavailableEarningsCalendar()),
            tradable_symbols=frozenset(SYMBOLS),
        )

    def event(self, day: date, symbol: str, reason: str, **detail: object) -> None:
        self.events.append(
            {"session": day.isoformat(), "symbol": symbol, "reason": reason, **detail}
        )

    def price(self, value: float, *, sell: bool = False) -> float:
        return value * (1 + (-1 if sell else 1) * self.costs.slippage_bps / 10_000)

    def sell(self, symbol: str, day: date, raw_price: float, reason: str, *, clock: str) -> None:
        """Every fill names when it became knowable: the open, inside the bar, or the close."""
        if clock not in FILL_CLOCKS:
            raise ValueError(f"unknown fill clock {clock!r} for {symbol} {reason}")
        p = self.positions.pop(symbol)
        price = self.price(raw_price, sell=True)
        notional, fee = fill_cost(price, p.qty, self.costs, sell=True, context=symbol)
        self.cash += notional - fee
        self.event(day, symbol, reason, side="sell", qty=p.qty, price=price, fee=fee, clock=clock)

    def protect(self, symbol: str, day: date, row: pd.Series[float], *, gap: bool) -> None:
        """``gap=True`` reads only the open; ``gap=False`` reads the bar's low/high (#281)."""
        p = self.positions[symbol]
        opened = float(row["open"])
        if gap:
            if opened <= p.stop:
                self.sell(symbol, day, opened, "stop_gap", clock="open")
            elif opened >= p.target:
                self.sell(symbol, day, opened, "target_gap", clock="open")
            return
        low, high = float(row["low"]), float(row["high"])
        if not (math.isfinite(low) and math.isfinite(high)):
            raise ValueError(f"intrabar protection needs a complete bar for {symbol} at {day}")
        if low <= p.stop:  # stop first on a daily-bar tie
            self.sell(symbol, day, p.stop, "stop", clock="intrabar")
        elif high >= p.target:
            self.sell(symbol, day, p.target, "target", clock="intrabar")

    def open_session(self, day: date, rows: dict[str, pd.Series[float]]) -> None:
        """Open-clock exits, then entries at the open, then the intrabar pass (#281).

        Entries see only cash and positions known at the open; a stop or target that trades
        later in the session can neither fund nor block them.
        """
        intrabar: list[str] = []
        for symbol in tuple(self.positions):
            position, row = self.positions[symbol], rows[symbol]
            if not math.isfinite(float(row["open"])):
                self.event(day, symbol, "held_bar_missing")
            elif position.exit_intent:
                self.sell(symbol, day, float(row["open"]), position.exit_intent, clock="open")
            else:
                self.protect(symbol, day, row, gap=True)
                if symbol in self.positions:
                    intrabar.append(symbol)
        for entry in self.entries:
            if self.fill_entry(day, entry, rows):
                intrabar.append(entry.proposal.symbol)
        self.entries = []
        for symbol in intrabar:
            self.protect(symbol, day, rows[symbol], gap=False)

    def fill_entry(self, day: date, entry: Entry, rows: dict[str, pd.Series[float]]) -> bool:
        """Fill one limit-on-open entry from open-clock state; True if it needs intrabar OCO."""
        p, row, qty = entry.proposal, rows[entry.proposal.symbol], entry.qty
        if p.symbol in self.positions:
            raise ValueError(f"pending entry for already-held {p.symbol} at {day}")
        if not math.isfinite(float(row["open"])):
            self.event(day, p.symbol, "entry_no_bar")
            return False
        price = self.price(float(row["open"]))
        if price > entry.limit:
            self.event(
                day, p.symbol, "entry_over_risk_cap", qty=qty, price=price, limit=entry.limit
            )
            return False
        notional, fee = fill_cost(price, qty, self.costs, sell=False, context=p.symbol)
        if notional + fee > self.cash:
            self.event(day, p.symbol, "entry_insufficient_cash")
            return False
        self.cash -= notional + fee
        held = Position(qty, price, p.stop, p.target, price, day)
        self.positions[p.symbol] = held
        self.event(
            day,
            p.symbol,
            "entry",
            side="buy",
            qty=qty,
            price=price,
            fee=fee,
            clock="open",
            limit=entry.limit,
            budget=entry.budget,
            stop=p.stop,
        )
        if price <= p.stop or price >= p.target:
            held.exit_intent = "entry_through_level"  # sold at a later open, never this bar
            return False
        return True

    def close_session(self, day: date, rows: dict[str, pd.Series[float]], *, decide: bool) -> None:
        for symbol, position in self.positions.items():
            if math.isfinite(float(rows[symbol]["close"])):
                position.mark = float(rows[symbol]["close"])
        gross = sum(p.qty * p.mark for p in self.positions.values())
        equity = self.cash + gross
        if not math.isfinite(equity) or equity <= 0 or self.cash < 0:
            raise ValueError("invalid replay account arithmetic")
        self.peak = max(self.peak, equity)
        portfolio = PortfolioView(
            TradingMode.BACKTEST,
            self.calendar.session_close(day),
            day,
            equity,
            self.previous_equity,
            self.peak,
            self.cash,
            tuple(PositionView(s, p.qty, p.price, p.mark) for s, p in self.positions.items()),
            (),
            self.latched,
        )
        current_halts = self.manager.entry_halts(portfolio)
        for halt in current_halts:
            if halt.kind not in {h.kind for h in self.latched}:
                self.event(day, "ACCOUNT", halt.reason)
        self.latched = tuple(h for h in current_halts if h.kind is HaltKind.DRAWDOWN)[:1]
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
        self, day: date, rows: dict[str, pd.Series[float]], equity: float, *, decide: bool
    ) -> list[EntryProposal]:
        proposals: list[EntryProposal] = []
        for rank, symbol in enumerate(SYMBOLS, 1):
            s = signal(symbol, day, rows[symbol])
            held = self.positions.get(symbol)
            if held:
                if s.close is None or s.sma200 is None or s.close <= s.sma200:
                    held.exit_intent = held.exit_intent or "trend_exit"
                if s.atr14 is None:
                    self.event(day, symbol, "atr_undefined")
                elif s.close is not None:
                    held.stop = max(held.stop, s.close - 3 * s.atr14)
            elif decide and s.eligible:
                assert s.close is not None  # noqa: S101 - signal invariant
                assert s.atr14 is not None  # noqa: S101 - signal invariant
                stop, target = s.close - 3 * s.atr14, s.close + 10 * s.atr14
                size = propose_position_size(
                    equity,
                    s.close,
                    stop,
                    max_risk_per_trade_pct=self.risk.max_risk_per_trade_pct,
                    max_position_pct=self.risk.max_position_pct,
                )
                proposals.append(
                    EntryProposal(
                        symbol,
                        day,
                        day,
                        VERSION,
                        "1",
                        rank,
                        0.0,
                        s.close,
                        s.atr14,
                        stop,
                        target,
                        size.shares,
                    )
                )
            elif decide:
                self.event(day, symbol, s.reason)
        return proposals

    def stage_entries(
        self, day: date, portfolio: PortfolioView, proposals: list[EntryProposal], gross: float
    ) -> None:
        equity = portfolio.equity
        remaining = self.risk.max_gross_exposure_pct * equity - gross
        for decision in self.manager.evaluate_entries(proposals, portfolio):
            p, qty = decision.proposal, decision.approved_shares
            if not decision.approved:
                self.event(day, p.symbol, "risk_rejected", reasons=decision.reasons)
                continue
            if remaining <= 0:
                self.event(day, p.symbol, "gross_capacity")
                continue
            budget = self.risk.max_risk_per_trade_pct * equity
            cap = entry_cap(qty, p.stop, budget, self.risk.max_position_pct * equity, remaining)
            if cap <= p.stop:
                self.event(day, p.symbol, "gross_capacity")
                continue
            self.entries.append(Entry(p, qty, cap, budget))
            remaining -= qty * cap


def summary(curve: list[dict[str, Any]], events: list[dict[str, Any]]) -> dict[str, Any]:
    peak, maximum = 5000.0, 0.0
    for row in curve:
        peak = max(peak, row["equity"])
        maximum = min(maximum, row["equity"] / peak - 1)
    return {
        "ending_equity": curve[-1]["equity"],
        "net_return": curve[-1]["equity"] / 5000 - 1,
        "cagr": (curve[-1]["equity"] / 5000) ** (252 / len(curve)) - 1,
        "max_drawdown": maximum,
        "entries": sum(e.get("side") == "buy" for e in events),
        "closed_trades": sum(e.get("side") == "sell" for e in events),
        "halt_events": sum(e["symbol"] == "ACCOUNT" for e in events),
        "average_gross_exposure": sum(r["gross_fraction"] for r in curve) / len(curve),
    }


def replay(
    frames: dict[str, pd.DataFrame], start: date, end: date, risk: RiskLimits, costs: CostSettings
) -> dict[str, Any]:
    if set(frames) != set(SYMBOLS):
        raise ValueError("baseline requires exactly SPY, QQQ and IWM")
    if any(f.empty for f in frames.values()):
        raise ValueError("baseline input frames must not be empty")
    cal = TradingCalendar()
    if not cal.is_session(start) or not cal.is_session(end) or start > end:
        raise ValueError("replay boundaries must be ordered XNYS sessions")
    sessions = cal.sessions_in_range(min(start, *(f.index[0].date() for f in frames.values())), end)
    features = {s: daily_features(f, sessions) for s, f in frames.items()}
    run = BaselineReplay(risk, costs, cal)
    benchmark: list[dict[str, Any]] = []
    qty = 0
    cash = 5000.0
    for day in (d for d in sessions if d >= start):
        rows = {s: cast("pd.Series[float]", f.loc[pd.Timestamp(day)]) for s, f in features.items()}
        spy = rows["SPY"]
        if not all(math.isfinite(float(spy[k])) for k in ("open", "close")):
            raise ValueError(f"SPY benchmark bar missing at {day}")
        if not benchmark:
            price = run.price(float(spy["open"]))
            qty = math.floor(3750 / price)
            notional, fee = fill_cost(price, qty, costs, sell=False, context="benchmark")
            cash -= notional + fee
        gross = qty * float(spy["close"])
        benchmark.append(
            {
                "session": day.isoformat(),
                "equity": cash + gross,
                "gross_fraction": gross / (cash + gross),
            }
        )
        run.open_session(day, rows)
        run.close_session(day, rows, decide=day < end)
    return {
        "strategy": VERSION,
        "summary": summary(run.curve, run.events),
        "benchmark_75pct_spy": summary(benchmark, [{"symbol": "SPY", "side": "buy"}]),
        "equity_curve": run.curve,
        "events": run.events,
        "open_positions": {s: asdict(p) for s, p in run.positions.items()},
        "labels": [
            "DESCRIPTIVE BASELINE: no alpha/pass gate",
            "PRICE RETURN: no dividends",
            "Unrealized positions marked at final close; no forced liquidation",
            "Daily OHLC, stop first; does not prove intrabar execution or SIM recovery",
        ],
    }
