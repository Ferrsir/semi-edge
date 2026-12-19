"""PAPER-ONLY periodic portfolio rebalancer and slippage logger (#287).

Built for the ``factor_etf_v1`` baseline (``QUAL``/``VLUE``/``MTUM``/``SHY``, quarterly; spec
``docs/specifications/factor_etf_v1.md``, PR #288), but strategy-agnostic: the input is a plain
``{symbol: target_weight}`` mapping (what ``factor_etf_v1.target_weights(...).weights`` in PR #292
returns) plus the broker account snapshot, so nothing here depends on unmerged strategy code.

Two layers:

* :func:`plan_rebalance` is **pure and deterministic**: targets, positions, cash, quotes, asset
  flags and :class:`RebalanceConstraints` in; a :class:`RebalancePlan` (sells first, then buys,
  each sorted by symbol, plus explicit skip reasons) out. No I/O, no clock, no broker.
* :class:`RebalanceExecutor` is a thin loop around a
  :class:`~semiedge.broker.fractional.FractionalGateway` and a
  :class:`~semiedge.state.rebalance_ledger.RebalanceLedger`. It is safe to rerun: each run first
  reconciles every recorded order of the rebalance with the broker, then sends at most the next
  step (new sells, or, once every sell is final, buys capped by the cash actually available).

Safety (``AGENTS.md`` rules 1, 2, 4):

* Orders are submitted only after
  :func:`semiedge.safety.modes.assert_order_submission_allowed` passes, re-read from settings
  before every send. SIM, scanner and backtest modes raise
  :class:`~semiedge.safety.modes.SafetyViolation` before the gateway is touched.
* This module builds no broker client and does not import ``alpaca`` (§0.2). The concrete PAPER
  gateway must come from ``create_paper_trading_client`` (see :mod:`semiedge.broker.fractional`).
* :func:`assert_within_approved_ceilings` refuses constraints above the pre-approved ceilings in
  :mod:`semiedge.safety.limits`. The ``factor_etf_v1`` weights (``1/3`` per sleeve, 100 % gross)
  exceed today's ceilings (25 % / 75 %), so paper activation stays blocked until the owner
  approves a ``config/risk_factor.yaml`` profile and its ceilings (#286). Nothing here raises a
  ceiling.
* Only simple ``market`` ``day`` orders, ``extended_hours=False``, during the regular session;
  long only (sells never exceed the held quantity); buys never exceed cash (no leverage); no
  options. Fractional ``qty`` (≤ 9 decimals) or ``notional`` (BUY only, ≥ $1, 2 decimals) only for
  assets whose runtime ``fractionable`` flag is true; otherwise whole shares or an explicit skip.
* Fail closed: stale or missing quotes, unknown/short/non-equity positions, unknown order
  outcomes, unmappable broker states and position/fill mismatches stop the run with an exception
  or an explicit block reason. One order per symbol per rebalance date, with a deterministic
  client order id, so a rerun never double-submits (partial fills are recorded, not chased).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from functools import partial
from typing import Final, Literal, Protocol, TypeVar, get_args

from semiedge.broker.account import AccountSnapshot, BrokerError
from semiedge.broker.fractional import (
    MIN_NOTIONAL,
    NOTIONAL_DECIMALS,
    QTY_DECIMALS,
    AssetInfo,
    BrokerRateLimited,
    FractionalBrokerOrder,
    FractionalGateway,
    FractionalOrderRequest,
    fractional_local_status,
    quantize_down,
)
from semiedge.broker.gateway import OrderRejected, UnmappableBrokerStatus
from semiedge.execution.client_ids import make_rebalance_client_order_id, rebalance_namespace
from semiedge.risk.types import OrderSide
from semiedge.safety.limits import RISK_LIMIT_CEILINGS
from semiedge.safety.modes import SafetyViolation, TradingMode, assert_order_submission_allowed
from semiedge.security.untrusted import UntrustedText
from semiedge.state._reader import StateStoreError
from semiedge.state.rebalance_ledger import (
    NewRebalanceOrder,
    RebalanceLedger,
    RebalanceOrderRecord,
    SlippageEntry,
)

__all__ = [
    "AllocationLine",
    "PriceQuote",
    "RebalanceConstraints",
    "RebalanceExecutor",
    "RebalanceInputError",
    "RebalanceJob",
    "RebalanceOrderIntent",
    "RebalancePlan",
    "RebalanceReport",
    "RegulatoryFeeSchedule",
    "RetryPolicy",
    "SkippedTrade",
    "assert_within_approved_ceilings",
    "estimate_regulatory_fees",
    "plan_rebalance",
    "slippage_bps",
]

_T = TypeVar("_T")
_SYMBOL: Final = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
_WEIGHT_TOLERANCE: Final = 1e-9
_QTY_TOLERANCE: Final = Decimal("0.000000001")
_ZERO: Final = Decimal(0)

QuoteSource = Literal["mid", "last", "open", "close"]
SkipReason = Literal[
    "within_drift_threshold",
    "below_min_trade",
    "below_one_whole_share",
    "asset_not_tradable",
    "cash_shortfall",
    "fractional_remainder_not_sellable",
    "already_traded_this_rebalance",
]
IntentReason = Literal["drift", "exit", "trim_over_max_position"]
RunStatus = Literal["complete", "in_progress", "blocked"]


class RebalanceInputError(ValueError):
    """Invalid or untrustworthy input; ``code`` names the reason (fail closed, never a default)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _aware(value: object, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise RebalanceInputError("invalid_input", f"{label} must be a timezone-aware datetime")
    return value


def _dec(value: float) -> Decimal:
    """The shortest exact decimal of a float (``repr`` round-trips), for quantity rounding."""
    return Decimal(repr(value))


# ------------------------------------------------------------------ inputs


@dataclass(frozen=True, slots=True)
class PriceQuote:
    """The reference price of one symbol at ``as_of`` (also the slippage reference)."""

    symbol: str
    price: float
    as_of: datetime
    source: QuoteSource

    def __post_init__(self) -> None:
        if type(self.symbol) is not str or _SYMBOL.fullmatch(self.symbol) is None:
            raise RebalanceInputError("invalid_quote", "quote symbol is malformed")
        if not _number(self.price) or self.price <= 0:
            raise RebalanceInputError("invalid_quote", f"{self.symbol}: price must be > 0")
        _aware(self.as_of, f"{self.symbol}: quote as_of")
        if self.source not in get_args(QuoteSource):
            raise RebalanceInputError("invalid_quote", f"{self.symbol}: unknown quote source")


_CONSTRAINT_KEYS: Final = (
    "max_positions",
    "max_position_pct",
    "max_gross_exposure_pct",
    "drift_threshold_pct",
    "min_trade_notional",
    "cash_buffer_pct",
    "max_quote_age_seconds",
    "allow_fractional_shares",
)
_IMMUTABLE_FALSE: Final = (
    "allow_leverage",
    "allow_short_selling",
    "allow_options",
    "allow_extended_hours",
)


@dataclass(frozen=True, slots=True)
class RebalanceConstraints:
    """Risk and churn limits for one rebalance, passed in by the caller (never a default file).

    There are no fields for leverage, shorting, options or extended hours: those are impossible
    here, not configurable. ``max_gross_exposure_pct`` above 1.0 (leverage) is refused.
    """

    max_positions: int
    max_position_pct: float
    max_gross_exposure_pct: float
    drift_threshold_pct: float  # trade a symbol only if |current - target weight| exceeds this
    min_trade_notional: float  # dollars; at least Alpaca's $1.00 minimum
    cash_buffer_pct: float  # fraction of equity never spent on buys (market-price drift)
    max_quote_age: timedelta  # older quotes are stale and refuse the plan
    allow_fractional: bool  # False: whole shares even for fractionable assets

    def __post_init__(self) -> None:
        def bad(message: str) -> RebalanceInputError:
            return RebalanceInputError("invalid_constraints", message)

        if type(self.max_positions) is not int or self.max_positions < 1:
            raise bad("max_positions must be an int >= 1")
        for name in ("max_position_pct", "max_gross_exposure_pct"):
            value = getattr(self, name)
            if not _number(value) or not 0 < value <= 1:
                raise bad(f"{name} must be in (0, 1] (no leverage)")
        if self.max_position_pct > self.max_gross_exposure_pct:
            raise bad("max_position_pct cannot exceed max_gross_exposure_pct")
        for name in ("drift_threshold_pct", "cash_buffer_pct"):
            value = getattr(self, name)
            if not _number(value) or not 0 <= value < 0.5:
                raise bad(f"{name} must be in [0, 0.5)")
        if not _number(self.min_trade_notional) or self.min_trade_notional < float(MIN_NOTIONAL):
            raise bad(f"min_trade_notional must be at least {MIN_NOTIONAL}")
        if not isinstance(self.max_quote_age, timedelta) or self.max_quote_age <= timedelta(0):
            raise bad("max_quote_age must be a positive timedelta")
        if type(self.allow_fractional) is not bool:
            raise bad("allow_fractional must be a bool")

    @classmethod
    def from_mapping(cls, raw: Mapping[str, object]) -> RebalanceConstraints:
        """Strictly parse a YAML-style mapping: every key required, unknown keys refused.

        The four immutable capability flags must be present and exactly ``false``.
        """
        if not isinstance(raw, Mapping):
            raise RebalanceInputError("invalid_constraints", "constraints must be a mapping")
        expected = set(_CONSTRAINT_KEYS) | set(_IMMUTABLE_FALSE)
        missing, unknown = sorted(expected - set(raw)), sorted(set(raw) - expected)
        if missing or unknown:
            raise RebalanceInputError(
                "invalid_constraints", f"missing keys {missing}, unknown keys {unknown}"
            )
        for name in _IMMUTABLE_FALSE:
            if raw[name] is not False:
                raise RebalanceInputError("invalid_constraints", f"{name} must be false")
        age = raw["max_quote_age_seconds"]
        if not _number(age):
            raise RebalanceInputError("invalid_constraints", "max_quote_age_seconds is not finite")
        floats = {}
        for name in (
            "max_position_pct",
            "max_gross_exposure_pct",
            "drift_threshold_pct",
            "min_trade_notional",
            "cash_buffer_pct",
        ):
            value = raw[name]
            if not _number(value):
                raise RebalanceInputError("invalid_constraints", f"{name} must be a number")
            floats[name] = float(value)  # type: ignore[arg-type]
        return cls(
            max_positions=raw["max_positions"],  # type: ignore[arg-type]
            max_quote_age=timedelta(seconds=float(age)),  # type: ignore[arg-type]
            allow_fractional=raw["allow_fractional_shares"],  # type: ignore[arg-type]
            **floats,
        )


def assert_within_approved_ceilings(constraints: RebalanceConstraints) -> None:
    """Raise :class:`SafetyViolation` if ``constraints`` exceed :data:`RISK_LIMIT_CEILINGS`.

    The executor calls this before any broker call. Raising a ceiling needs the human owner
    (``AGENTS.md`` rule 2; ``config/risk_factor.yaml`` is pending in #286).
    """
    violations = [
        f"{name}={getattr(constraints, name)} > ceiling {getattr(RISK_LIMIT_CEILINGS, name)}"
        for name in ("max_positions", "max_position_pct", "max_gross_exposure_pct")
        if getattr(constraints, name) > getattr(RISK_LIMIT_CEILINGS, name)
    ]
    if violations:
        raise SafetyViolation(
            "rebalance constraints exceed the pre-approved ceilings in semiedge/safety/limits.py "
            "(owner approval of a factor risk profile, #286, is required): " + "; ".join(violations)
        )


# ------------------------------------------------------------------ plan


@dataclass(frozen=True, slots=True)
class RebalanceOrderIntent:
    """One planned order: a simple market ``day`` order sized by ``qty`` xor ``notional``."""

    symbol: str
    side: OrderSide
    qty: Decimal | None
    notional: Decimal | None
    fractional: bool
    reference_price: float
    reference_as_of: datetime
    reference_source: QuoteSource
    position_qty_before: Decimal
    estimated_value: float
    reason: IntentReason
    order_type: Literal["market"] = "market"
    time_in_force: Literal["day"] = "day"
    extended_hours: Literal[False] = False

    def __post_init__(self) -> None:
        if (self.qty is None) == (self.notional is None):
            raise ValueError("exactly one of qty or notional must be set")
        if self.notional is not None and (self.side is not OrderSide.BUY or not self.fractional):
            raise ValueError("notional is only used for fractional BUY orders")
        if self.qty is not None and not self.fractional and self.qty != self.qty.to_integral():
            raise ValueError("a whole-share order needs an integral qty")
        if self.time_in_force != "day" or self.order_type != "market" or self.extended_hours:
            raise ValueError("rebalance orders are regular-session market day orders")


@dataclass(frozen=True, slots=True)
class SkippedTrade:
    symbol: str
    side: OrderSide | None
    reason: SkipReason
    detail: str


@dataclass(frozen=True, slots=True)
class AllocationLine:
    symbol: str
    held_qty: Decimal
    price: float | None
    current_weight: float
    target_weight: float


@dataclass(frozen=True, slots=True)
class RebalancePlan:
    equity: float  # cash + positions at the quotes
    cash: float
    spendable_cash: float  # min(cash, buying_power): the most buys may ever spend
    buy_budget: float  # spendable + estimated sell proceeds - reserved - buffer, floored at 0
    buy_scale: float  # 1.0, or < 1.0 when buys were scaled down to the budget
    allocations: tuple[AllocationLine, ...]
    orders: tuple[RebalanceOrderIntent, ...]  # sells (by symbol), then buys (by symbol)
    skipped: tuple[SkippedTrade, ...]

    @property
    def sells(self) -> tuple[RebalanceOrderIntent, ...]:
        return tuple(o for o in self.orders if o.side is OrderSide.SELL)

    @property
    def buys(self) -> tuple[RebalanceOrderIntent, ...]:
        return tuple(o for o in self.orders if o.side is OrderSide.BUY)


def _validated_targets(
    targets: Mapping[str, float], constraints: RebalanceConstraints
) -> dict[str, float]:
    if not isinstance(targets, Mapping) or not targets:
        raise RebalanceInputError("invalid_targets", "targets must be a non-empty mapping")
    weights: dict[str, float] = {}
    for symbol in sorted(targets):
        weight = targets[symbol]
        if type(symbol) is not str or _SYMBOL.fullmatch(symbol) is None:
            raise RebalanceInputError("invalid_targets", f"malformed symbol {symbol!r}")
        if not _number(weight) or not 0 <= weight <= 1:
            raise RebalanceInputError("invalid_targets", f"{symbol}: weight must be in [0, 1]")
        if weight > constraints.max_position_pct + _WEIGHT_TOLERANCE:
            raise RebalanceInputError(
                "invalid_targets",
                f"{symbol}: weight {weight} exceeds max_position_pct "
                f"{constraints.max_position_pct}",
            )
        weights[symbol] = float(weight)
    gross = math.fsum(weights.values())
    if gross > constraints.max_gross_exposure_pct + _WEIGHT_TOLERANCE:
        raise RebalanceInputError(
            "invalid_targets",
            f"gross weight {gross} exceeds max_gross_exposure_pct "
            f"{constraints.max_gross_exposure_pct}",
        )
    if sum(1 for w in weights.values() if w > 0) > constraints.max_positions:
        raise RebalanceInputError("invalid_targets", "more non-zero targets than max_positions")
    return weights


def _validated_positions(
    positions: Mapping[str, Decimal], universe: Mapping[str, float]
) -> dict[str, Decimal]:
    if not isinstance(positions, Mapping):
        raise RebalanceInputError("invalid_position", "positions must be a mapping")
    held: dict[str, Decimal] = {}
    for symbol in sorted(positions):
        qty = positions[symbol]
        if type(qty) is not Decimal or not qty.is_finite():
            raise RebalanceInputError("invalid_position", f"{symbol!r}: qty must be a Decimal")
        if qty <= 0:
            raise RebalanceInputError("short_position", f"{symbol}: only long positions allowed")
        if symbol not in universe:
            raise RebalanceInputError(
                "unknown_position", f"{symbol} is held but is not in the target universe"
            )
        held[symbol] = qty
    return held


def _validated_quote(
    prices: Mapping[str, PriceQuote], symbol: str, now: datetime, max_age: timedelta
) -> PriceQuote:
    quote = prices.get(symbol)
    if quote is None:
        raise RebalanceInputError("missing_quote", f"no quote for {symbol}")
    if not isinstance(quote, PriceQuote) or quote.symbol != symbol:
        raise RebalanceInputError("invalid_quote", f"quote for {symbol} is malformed")
    if quote.as_of > now:
        raise RebalanceInputError("stale_quote", f"{symbol}: quote is timestamped in the future")
    if now - quote.as_of > max_age:
        raise RebalanceInputError("stale_quote", f"{symbol}: quote is older than {max_age}")
    return quote


@dataclass(frozen=True, slots=True)
class _Candidate:
    symbol: str
    side: OrderSide
    value: float  # dollars to trade (positive)
    exit: bool
    reason: IntentReason
    fractional: bool
    quote: PriceQuote
    held: Decimal


def plan_rebalance(
    targets: Mapping[str, float],
    positions: Mapping[str, Decimal],
    cash: float,
    prices: Mapping[str, PriceQuote],
    constraints: RebalanceConstraints,
    *,
    assets: Mapping[str, AssetInfo],
    now: datetime,
    buying_power: float | None = None,
    reserved_cash: float = 0.0,
    frozen_symbols: frozenset[str] = frozenset(),
) -> RebalancePlan:
    """Plan the orders that move ``positions`` toward ``targets``. Pure and deterministic.

    ``targets`` must name every symbol of the universe (zero weight = hold none); a held symbol
    outside it is an unknown position and refuses the plan. ``cash`` is the account's settled-or-
    not cash balance (no margin); it values the account (``equity = cash + positions``) and so
    drives weights and sell sizes. ``buying_power`` (the broker's figure, if given) only caps buys:
    buys never spend more than ``min(cash, buying_power)``, so neither margin nor a broker hold is
    ever used (F-1251). ``reserved_cash`` is already committed to open buy orders.
    ``frozen_symbols`` already have an order for this rebalance and get no new one.
    """
    if not isinstance(constraints, RebalanceConstraints):
        raise RebalanceInputError("invalid_constraints", "constraints must be RebalanceConstraints")
    _aware(now, "now")
    weights = _validated_targets(targets, constraints)
    held = _validated_positions(positions, weights)
    if not _number(cash) or cash < 0:
        raise RebalanceInputError("negative_cash", "cash must be finite and >= 0 (no margin)")
    if buying_power is not None and (not _number(buying_power) or buying_power < 0):
        raise RebalanceInputError("invalid_input", "buying_power must be finite and >= 0")
    if not _number(reserved_cash) or reserved_cash < 0:
        raise RebalanceInputError("invalid_input", "reserved_cash must be finite and >= 0")
    if not isinstance(frozen_symbols, frozenset) or not frozen_symbols <= set(weights):
        raise RebalanceInputError("invalid_input", "frozen_symbols must be universe symbols")

    needed = [s for s in weights if weights[s] > 0 or s in held]
    quotes = {s: _validated_quote(prices, s, now, constraints.max_quote_age) for s in needed}
    equity = float(cash) + math.fsum(float(held[s]) * quotes[s].price for s in held)
    if equity <= 0:
        raise RebalanceInputError("non_positive_equity", "account equity must be positive")

    allocations: list[AllocationLine] = []
    candidates: list[_Candidate] = []
    skipped: list[SkippedTrade] = []
    for symbol, target in weights.items():
        qty = held.get(symbol, _ZERO)
        quote = quotes.get(symbol)
        value = float(qty) * quote.price if quote is not None else 0.0
        price = quote.price if quote is not None else None
        allocations.append(AllocationLine(symbol, qty, price, value / equity, target))
        if quote is None:
            continue  # zero target and nothing held: nothing to do
        decision = _decide(symbol, target, qty, quote, equity, constraints, assets, frozen_symbols)
        if isinstance(decision, SkippedTrade):
            skipped.append(decision)
        else:
            candidates.append(decision)

    sells, proceeds = _plan_sells(
        [c for c in candidates if c.side is OrderSide.SELL], constraints, skipped
    )
    spendable = float(cash) if buying_power is None else min(float(cash), float(buying_power))
    buffer = constraints.cash_buffer_pct * equity
    budget = max(0.0, spendable + proceeds - reserved_cash - buffer)
    buys, scale = _plan_buys(
        [c for c in candidates if c.side is OrderSide.BUY], budget, constraints, skipped
    )
    return RebalancePlan(
        equity=equity,
        cash=float(cash),
        spendable_cash=spendable,
        buy_budget=budget,
        buy_scale=scale,
        allocations=tuple(allocations),
        orders=(*sells, *buys),
        skipped=tuple(sorted(skipped, key=lambda s: (s.symbol, s.reason))),
    )


def _decide(  # noqa: PLR0917 - private helper of plan_rebalance
    symbol: str,
    target: float,
    qty: Decimal,
    quote: PriceQuote,
    equity: float,
    constraints: RebalanceConstraints,
    assets: Mapping[str, AssetInfo],
    frozen_symbols: frozenset[str],
) -> _Candidate | SkippedTrade:
    """Whether one symbol trades, and why (an explicit skip reason otherwise)."""
    value = float(qty) * quote.price
    weight = value / equity
    delta = target * equity - value
    side = OrderSide.BUY if delta > 0 else OrderSide.SELL
    exit_ = target == 0 and qty > 0
    # Above max_position_pct a trim is due regardless of drift, once it is big enough to trade.
    overweight = (weight - constraints.max_position_pct) * equity
    trim = delta < 0 and overweight >= constraints.min_trade_notional
    if not (exit_ or trim or abs(weight - target) > constraints.drift_threshold_pct):
        detail = f"weight {weight:.6f} vs target {target:.6f}"
        return SkippedTrade(symbol, None, "within_drift_threshold", detail)
    if symbol in frozen_symbols:
        return SkippedTrade(symbol, side, "already_traded_this_rebalance", "one order per date")
    asset = assets.get(symbol)
    if asset is None:
        raise RebalanceInputError("missing_asset", f"no runtime asset flags for {symbol}")
    if not isinstance(asset, AssetInfo) or asset.symbol != symbol:
        raise RebalanceInputError("invalid_asset", f"asset flags for {symbol} are malformed")
    if not asset.can_trade:
        detail = f"status={asset.status} tradable={asset.tradable} class={asset.asset_class}"
        return SkippedTrade(symbol, side, "asset_not_tradable", detail)
    reason: IntentReason = "exit" if exit_ else "trim_over_max_position" if trim else "drift"
    fractional = constraints.allow_fractional and asset.fractionable
    return _Candidate(symbol, side, abs(delta), exit_, reason, fractional, quote, qty)


def _intent(
    c: _Candidate, *, qty: Decimal | None, notional: Decimal | None
) -> RebalanceOrderIntent:
    value = float(notional) if notional is not None else float(qty or _ZERO) * c.quote.price
    return RebalanceOrderIntent(
        symbol=c.symbol,
        side=c.side,
        qty=qty,
        notional=notional,
        fractional=c.fractional,
        reference_price=c.quote.price,
        reference_as_of=c.quote.as_of,
        reference_source=c.quote.source,
        position_qty_before=c.held,
        estimated_value=value,
        reason=c.reason,
    )


def _plan_sells(
    candidates: list[_Candidate], constraints: RebalanceConstraints, skipped: list[SkippedTrade]
) -> tuple[list[RebalanceOrderIntent], float]:
    places = QTY_DECIMALS
    intents: list[RebalanceOrderIntent] = []
    for c in candidates:
        sellable = quantize_down(c.held, places if c.fractional else 0)
        if c.exit:
            qty = sellable
        else:
            qty = min(
                quantize_down(_dec(c.value / c.quote.price), places if c.fractional else 0),
                sellable,
            )
        if c.exit and not c.fractional and c.held > sellable:
            skipped.append(
                SkippedTrade(
                    c.symbol,
                    OrderSide.SELL,
                    "fractional_remainder_not_sellable",
                    f"{c.held - sellable} shares stay; asset is not fractionable",
                )
            )
        if qty <= 0:
            reason: SkipReason = "below_min_trade" if c.fractional else "below_one_whole_share"
            skipped.append(SkippedTrade(c.symbol, OrderSide.SELL, reason, f"value {c.value:.2f}"))
            continue
        if float(qty) * c.quote.price < constraints.min_trade_notional:
            skipped.append(
                SkippedTrade(
                    c.symbol,
                    OrderSide.SELL,
                    "below_min_trade",
                    f"{float(qty) * c.quote.price:.2f} < {constraints.min_trade_notional}",
                )
            )
            continue
        intents.append(_intent(c, qty=qty, notional=None))
    return intents, math.fsum(i.estimated_value for i in intents)


def _buy_size(
    c: _Candidate, value: float, constraints: RebalanceConstraints
) -> tuple[Decimal | None, Decimal | None, float]:
    """``(qty, notional, estimated cost)`` for spending at most ``value`` dollars."""
    if c.fractional:
        notional = quantize_down(_dec(value), NOTIONAL_DECIMALS)
        return None, notional, float(notional)
    qty = quantize_down(_dec(value / c.quote.price), 0)
    return qty, None, float(qty) * c.quote.price


def _plan_buys(
    candidates: list[_Candidate],
    budget: float,
    constraints: RebalanceConstraints,
    skipped: list[SkippedTrade],
) -> tuple[list[RebalanceOrderIntent], float]:
    wanted = math.fsum(c.value for c in candidates)
    scale = 1.0 if wanted <= budget else budget / wanted
    minimum = max(constraints.min_trade_notional, float(MIN_NOTIONAL))
    intents: list[RebalanceOrderIntent] = []
    for c in candidates:
        qty, notional, cost = _buy_size(c, c.value * scale, constraints)
        if cost >= minimum and (qty is None or qty > 0):
            intents.append(_intent(c, qty=qty, notional=notional))
            continue
        full_qty, _, full_cost = _buy_size(c, c.value, constraints)
        if scale < 1.0 and full_cost >= minimum and (full_qty is None or full_qty > 0):
            reason: SkipReason = "cash_shortfall"
        elif qty is not None and full_qty == 0:
            reason = "below_one_whole_share"
        else:
            reason = "below_min_trade"
        skipped.append(
            SkippedTrade(
                c.symbol, OrderSide.BUY, reason, f"wanted {c.value:.2f}, budget scale {scale:.6f}"
            )
        )
    spent = math.fsum(i.estimated_value for i in intents)
    if spent > budget + 1e-6:  # pragma: no cover - rounding is always downward
        raise RebalanceInputError("internal", "planned buys exceed the cash budget")
    return intents, scale


# ------------------------------------------------------------------ slippage and fees


@dataclass(frozen=True, slots=True)
class RegulatoryFeeSchedule:
    """Estimated *live* regulatory fees (Alpaca paper deducts none); recorded separately.

    Rates are inputs, not constants: the caller passes the schedule in force for the trade date
    (e.g. the 2026 values in ``docs/research/alpaca_paper_execution_2026.md``, PR #288).
    """

    label: str
    sec_fee_per_dollar_sold: float
    taf_per_share_sold: float
    taf_max_per_trade: float
    cat_per_share: float

    def __post_init__(self) -> None:
        if type(self.label) is not str or not self.label:
            raise ValueError("fee schedule label must be a non-empty string")
        for name in (
            "sec_fee_per_dollar_sold",
            "taf_per_share_sold",
            "taf_max_per_trade",
            "cat_per_share",
        ):
            value = getattr(self, name)
            if not _number(value) or value < 0:
                raise ValueError(f"{name} must be a finite number >= 0")


def _ceil_cents(value: float) -> float:
    return float(_dec(value).quantize(Decimal("0.01"), rounding=ROUND_CEILING))


def estimate_regulatory_fees(
    side: OrderSide, qty: Decimal, price: float, schedule: RegulatoryFeeSchedule
) -> tuple[float, float, float]:
    """``(sec, taf, cat)`` estimated for one order as a single aggregate fill.

    SEC §31 and FINRA TAF apply to sells only and round up to the cent (TAF capped per trade);
    CAT applies to both sides per share.
    """
    shares = float(qty)
    cat = shares * schedule.cat_per_share
    if side is OrderSide.BUY:
        return 0.0, 0.0, cat
    sec = _ceil_cents(shares * price * schedule.sec_fee_per_dollar_sold)
    taf = min(_ceil_cents(shares * schedule.taf_per_share_sold), schedule.taf_max_per_trade)
    return sec, float(taf), cat


def slippage_bps(side: OrderSide, reference_price: float, fill_price: float) -> float:
    """Signed slippage in basis points; positive is a cost (paid more / received less)."""
    raw = (fill_price - reference_price) / reference_price * 10_000.0
    return raw if side is OrderSide.BUY else -raw


# ------------------------------------------------------------------ executor


class SubmissionSettings(Protocol):
    """The safety flags the executor re-reads before every submission (``AppSettings`` fits)."""

    @property
    def trading_mode(self) -> TradingMode: ...
    @property
    def enable_order_submission(self) -> bool: ...
    @property
    def allow_live_trading(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Bounded exponential backoff for HTTP 429 only (Alpaca: 200 requests/minute)."""

    max_attempts: int = 4
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 8.0

    def __post_init__(self) -> None:
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 10:
            raise ValueError("max_attempts must be an int from 1 to 10")
        if not _number(self.base_delay_seconds) or self.base_delay_seconds < 0:
            raise ValueError("base_delay_seconds must be >= 0")
        if not _number(self.max_delay_seconds) or not 0 <= self.max_delay_seconds <= 60:
            raise ValueError("max_delay_seconds must be in [0, 60]")


@dataclass(frozen=True, slots=True)
class RebalanceJob:
    strategy: str  # e.g. "factor_etf_v1"; also the client-id namespace
    rebalance_date: date  # the decision session
    targets: Mapping[str, float]
    quotes: Mapping[str, PriceQuote]
    constraints: RebalanceConstraints


@dataclass(frozen=True, slots=True)
class RebalanceReport:
    """``complete``: nothing left to do; ``in_progress``: rerun later; ``blocked``: see reasons.

    ``submitted`` lists the client ids *attempted* in this run, whatever their outcome (accepted,
    rejected, unknown or adopted after a duplicate-id rejection); ``orders`` has their states.
    """

    status: RunStatus
    strategy: str
    rebalance_date: date
    submitted: tuple[str, ...]
    orders: tuple[RebalanceOrderRecord, ...]
    plan: RebalancePlan | None
    block_reasons: tuple[str, ...]


def _broker_positions(snapshot: AccountSnapshot) -> dict[str, Decimal]:
    held: dict[str, Decimal] = {}
    for position in snapshot.positions:
        if position.side != "long" or position.qty <= 0:
            raise RebalanceInputError("short_position", f"{position.symbol}: short position")
        if position.asset_class != "us_equity":
            raise RebalanceInputError(
                "unsupported_asset_class", f"{position.symbol}: {position.asset_class} position"
            )
        held[position.symbol] = _dec(position.qty)
    return held


def _untrusted(exc: BaseException) -> str:
    return UntrustedText.from_raw("broker", f"{type(exc).__name__}: {exc}", max_len=300).text


class RebalanceExecutor:
    """Runs one rebalance step against a PAPER gateway; safe to call repeatedly."""

    def __init__(
        self,
        gateway: FractionalGateway,
        ledger: RebalanceLedger,
        *,
        settings: Callable[[], SubmissionSettings],
        fee_schedule: RegulatoryFeeSchedule,
        sleep: Callable[[float], None],
        retry: RetryPolicy | None = None,
    ) -> None:
        if not isinstance(ledger, RebalanceLedger):
            raise TypeError("ledger must be a RebalanceLedger")
        if not isinstance(fee_schedule, RegulatoryFeeSchedule):
            raise TypeError("fee_schedule must be a RegulatoryFeeSchedule")
        self._gateway = gateway
        self._ledger = ledger
        self._settings = settings
        self._fees = fee_schedule
        self._sleep = sleep
        self._retry = retry or RetryPolicy()

    # ------------------------------------------------------------ safety

    def _assert_submission_allowed(self) -> None:
        s = self._settings()
        assert_order_submission_allowed(
            s.trading_mode,
            enable_order_submission=s.enable_order_submission,
            allow_live_trading=s.allow_live_trading,
        )

    def _with_retry(self, call: Callable[[], _T]) -> _T:
        policy = self._retry
        for attempt in range(1, policy.max_attempts + 1):
            try:
                return call()
            except BrokerRateLimited:
                if attempt == policy.max_attempts:
                    raise
                delay = policy.base_delay_seconds * 2 ** (attempt - 1)
                self._sleep(min(delay, policy.max_delay_seconds))
        raise AssertionError("unreachable")  # pragma: no cover

    # ------------------------------------------------------------ run

    def run(self, job: RebalanceJob, *, now: datetime) -> RebalanceReport:
        """Reconcile recorded orders, then send the next step. See the module docstring.

        ``now`` (tz-aware UTC; callers pass ``Clock.now()``) judges quote staleness and stamps
        every ledger write of this run; nothing here reads the wall clock.
        """
        self._assert_submission_allowed()  # SIM/scanner/backtest never reach the gateway
        _aware(now, "now")
        if not isinstance(job, RebalanceJob):
            raise TypeError("job must be a RebalanceJob")
        if not isinstance(job.constraints, RebalanceConstraints):  # F-1258: before any use
            raise RebalanceInputError(
                "invalid_constraints", "constraints must be RebalanceConstraints"
            )
        assert_within_approved_ceilings(job.constraints)
        _validated_targets(job.targets, job.constraints)  # before any symbol reaches the broker
        if type(job.rebalance_date) is not date:
            raise RebalanceInputError("invalid_input", "rebalance_date must be a date")
        namespace = rebalance_namespace(job.strategy)

        blocks = self._reconcile(job, now)
        if blocks:
            return self._report(job, "blocked", (), None, blocks)
        snapshot = self._with_retry(self._gateway.get_account_snapshot)
        blocks = [f"account_blocked:{r.value}" for r in snapshot.block_reasons]
        if not snapshot.market_is_open:
            blocks.append("market_closed")  # regular session only; no extended hours
        positions = _broker_positions(snapshot)
        rows = self._ledger.orders_for(job.strategy, job.rebalance_date)
        blocks += _position_mismatches(rows, positions)
        if blocks:
            return self._report(job, "blocked", (), None, blocks)

        assets = {s: self._read_asset(s) for s in sorted(job.targets)}
        plan = plan_rebalance(
            job.targets,
            positions,
            snapshot.cash,  # values the account; buying power only caps buys (F-1251)
            job.quotes,
            job.constraints,
            assets=assets,
            now=now,
            buying_power=snapshot.buying_power,
            reserved_cash=_reserved_for_open_buys(rows),
            frozen_symbols=frozenset(r.symbol for r in rows if r.symbol in job.targets),
        )
        open_sells = any(r.side is OrderSide.SELL and not r.is_terminal for r in rows)
        if plan.sells:
            batch = plan.sells  # sells first; buys wait until every sell is final
        elif open_sells:
            batch = ()
        else:
            batch = plan.buys  # capped by the cash left after the sells filled

        submitted: list[str] = []
        for intent in batch:
            client_id, block = self._submit(job, namespace, intent, now)
            submitted.append(client_id)
            if block is not None:
                return self._report(job, "blocked", tuple(submitted), plan, [block])

        rows = self._ledger.orders_for(job.strategy, job.rebalance_date)
        done = not plan.orders and all(r.is_terminal for r in rows)
        return self._report(job, "complete" if done else "in_progress", tuple(submitted), plan, [])

    def _report(
        self,
        job: RebalanceJob,
        status: RunStatus,
        submitted: tuple[str, ...],
        plan: RebalancePlan | None,
        blocks: list[str],
    ) -> RebalanceReport:
        return RebalanceReport(
            status=status,
            strategy=job.strategy,
            rebalance_date=job.rebalance_date,
            submitted=submitted,
            orders=self._ledger.orders_for(job.strategy, job.rebalance_date),
            plan=plan,
            block_reasons=tuple(blocks),
        )

    def _read_asset(self, symbol: str) -> AssetInfo:
        asset = self._with_retry(partial(self._gateway.read_asset, symbol))
        if not isinstance(asset, AssetInfo) or asset.symbol != symbol:
            raise RebalanceInputError("invalid_asset", f"broker asset flags for {symbol} mismatch")
        return asset

    # ------------------------------------------------------------ reconcile

    def _reconcile(self, job: RebalanceJob, now: datetime) -> list[str]:
        """Bring every recorded order of this rebalance up to date; return block reasons."""
        blocks: list[str] = []
        for row in self._ledger.orders_for(job.strategy, job.rebalance_date):
            if row.is_terminal:
                self._record_slippage(row, now)  # idempotent; covers a crash after the transition
                continue
            try:
                order = self._with_retry(
                    partial(self._gateway.lookup_fractional_order, row.client_order_id)
                )
            except BrokerError as exc:
                blocks.append(f"lookup_failed:{row.client_order_id}:{_untrusted(exc)}")
                continue
            if order is None:
                if row.status in ("submitting", "unknown"):
                    self._ledger.mark_unknown(row.client_order_id, error="lookup_absent", now=now)
                    blocks.append(f"unknown_order:{row.client_order_id}")
                else:
                    blocks.append(f"order_missing_at_broker:{row.client_order_id}")
                continue
            block = self._apply(row.client_order_id, order, now)
            if block is not None:
                blocks.append(block)
        return blocks

    def _apply(self, client_id: str, order: FractionalBrokerOrder, now: datetime) -> str | None:
        """Record one broker observation; a block reason if it cannot be trusted."""
        row = self._ledger.order(client_id)
        if row is None:  # pragma: no cover - callers only pass recorded ids
            return f"unrecorded_order:{client_id}"
        if (
            order.client_order_id != client_id
            or order.symbol != row.symbol
            or order.side is not row.side
            or order.qty != row.qty
            or order.notional != row.notional
        ):
            return f"broker_order_mismatch:{client_id}"
        try:
            status = fractional_local_status(order)
            record = self._ledger.record_broker_state(
                client_id,
                status=status,
                broker_order_id=order.broker_order_id,
                broker_status=order.status.value,
                filled_qty=order.filled_qty,
                filled_avg_price=order.filled_avg_price,
                broker_updated_at=order.updated_at,
                now=now,
            )
        except (UnmappableBrokerStatus, StateStoreError) as exc:
            return f"untrusted_broker_state:{client_id}:{_untrusted(exc)}"
        self._record_slippage(record, now)
        return None

    def _record_slippage(self, row: RebalanceOrderRecord, now: datetime) -> None:
        if row.status == "rejected" or not row.is_terminal or row.filled_qty <= 0:
            return
        fill = row.filled_avg_price
        if fill is None or row.broker_updated_at is None:  # pragma: no cover - ledger invariant
            raise StateStoreError(f"{row.client_order_id}: a fill without price or timestamp")
        sec, taf, cat = estimate_regulatory_fees(row.side, row.filled_qty, fill, self._fees)
        self._ledger.record_slippage(
            SlippageEntry(
                client_order_id=row.client_order_id,
                strategy=row.strategy,
                rebalance_date=row.rebalance_date,
                symbol=row.symbol,
                side=row.side,
                intended_qty=row.qty,
                intended_notional=row.notional,
                reference_price=row.reference_price,
                reference_source=row.reference_source,
                reference_as_of=row.reference_as_of,
                filled_qty=row.filled_qty,
                fill_price=fill,
                slippage_bps=slippage_bps(row.side, row.reference_price, fill),
                final_status=row.status,
                filled_at=row.broker_updated_at,
                est_sec_fee=sec,
                est_taf_fee=taf,
                est_cat_fee=cat,
                fee_schedule=self._fees.label,
            ),
            now=now,
        )

    # ------------------------------------------------------------ submit

    def _submit(
        self, job: RebalanceJob, namespace: str, intent: RebalanceOrderIntent, now: datetime
    ) -> tuple[str, str | None]:
        """Send one intent; ``(client id, block reason or None)``."""
        client_id = make_rebalance_client_order_id(namespace, job.rebalance_date, intent.symbol)
        order_request = FractionalOrderRequest(
            client_order_id=client_id,
            symbol=intent.symbol,
            side=intent.side,
            qty=intent.qty,
            notional=intent.notional,
        )
        self._assert_submission_allowed()  # re-read before every write, never cached
        self._ledger.begin_submit(
            NewRebalanceOrder(
                client_order_id=client_id,
                strategy=job.strategy,
                rebalance_date=job.rebalance_date,
                symbol=intent.symbol,
                side=intent.side,
                qty=intent.qty,
                notional=intent.notional,
                fractional=intent.fractional,
                reference_price=intent.reference_price,
                reference_source=intent.reference_source,
                reference_as_of=intent.reference_as_of,
                position_qty_before=intent.position_qty_before,
            ),
            now=now,
        )
        try:
            order = self._with_retry(partial(self._send_once, order_request))
        except OrderRejected as exc:
            if exc.duplicate_client_order_id:
                # The broker already holds this id (e.g. a wiped ledger): adopt, never resend.
                self._ledger.mark_unknown(client_id, error="duplicate_client_order_id", now=now)
                return client_id, self._adopt(client_id, now)
            self._ledger.mark_rejected(client_id, error=_untrusted(exc), now=now)
            return client_id, None
        except SafetyViolation:
            self._ledger.mark_unknown(client_id, error="safety_violation", now=now)
            raise
        except BrokerError as exc:  # rate limit exhausted, outcome unknown, malformed response
            self._ledger.mark_unknown(client_id, error=_untrusted(exc), now=now)
            return client_id, f"unknown_order:{client_id}"
        return client_id, self._apply(client_id, order, now)

    def _send_once(self, order_request: FractionalOrderRequest) -> FractionalBrokerOrder:
        """One send attempt; the safety flags are re-read before each one, 429 retries included."""
        self._assert_submission_allowed()
        return self._gateway.send_fractional_order(order_request)

    def _adopt(self, client_id: str, now: datetime) -> str | None:
        try:
            order = self._with_retry(partial(self._gateway.lookup_fractional_order, client_id))
        except BrokerError as exc:
            return f"lookup_failed:{client_id}:{_untrusted(exc)}"
        if order is None:
            return f"unknown_order:{client_id}"
        return self._apply(client_id, order, now)


def _reserved_for_open_buys(rows: tuple[RebalanceOrderRecord, ...]) -> float:
    """Estimated cash still committed to open BUY orders of this rebalance."""
    reserved = 0.0
    for row in rows:
        if row.side is not OrderSide.BUY or row.is_terminal:
            continue
        spent = float(row.filled_qty) * (row.filled_avg_price or row.reference_price)
        planned = (
            float(row.notional)
            if row.notional is not None
            else float(row.qty or _ZERO) * row.reference_price
        )
        reserved += max(0.0, planned - spent)
    return reserved


def _position_mismatches(
    rows: tuple[RebalanceOrderRecord, ...], positions: Mapping[str, Decimal]
) -> list[str]:
    """Final orders whose fills the broker positions do not confirm (fail closed)."""
    found: list[str] = []
    for row in rows:
        if not row.is_terminal:
            continue
        sign = 1 if row.side is OrderSide.BUY else -1
        expected = row.position_qty_before + sign * row.filled_qty
        actual = positions.get(row.symbol, _ZERO)
        if abs(actual - expected) > _QTY_TOLERANCE:
            found.append(
                f"position_mismatch:{row.symbol}: broker {actual} != expected {expected} after "
                f"{row.client_order_id}"
            )
    return found
