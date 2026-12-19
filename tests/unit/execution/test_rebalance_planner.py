"""Pure, deterministic rebalance planning (#287): ``plan_rebalance`` has no I/O and no clock."""

from __future__ import annotations

import math
import random
from datetime import timedelta
from decimal import Decimal

import pytest

from rebalance_support import (
    NOW,
    PRICES,
    STATIC_EW_TARGETS,
    asset,
    constraints,
    fixture_constraints,
    quotes,
)
from semiedge.broker.fractional import AssetInfo
from semiedge.execution.rebalancer import (
    RebalanceConstraints,
    RebalanceInputError,
    RebalancePlan,
    plan_rebalance,
)
from semiedge.risk.types import OrderSide

ASSETS = {s: asset(s) for s in PRICES}
SAFE = {"QUAL": 0.25, "VLUE": 0.25, "MTUM": 0.25, "SHY": 0.0}


def plan(
    targets: dict[str, float] | None = None,
    positions: dict[str, Decimal] | None = None,
    cash: float = 5000.0,
    *,
    limits: RebalanceConstraints | None = None,
    assets: dict[str, AssetInfo] | None = None,
    prices: dict[str, float] | None = None,
    **kwargs: object,
) -> RebalancePlan:
    return plan_rebalance(
        targets if targets is not None else SAFE,
        positions or {},
        cash,
        quotes(prices),
        limits or constraints(),
        assets=assets or ASSETS,
        now=NOW,
        **kwargs,  # type: ignore[arg-type]
    )


def test_fixture_mirrors_the_values_proposed_in_286_and_parses_strictly() -> None:
    limits = fixture_constraints()
    assert (limits.max_positions, limits.max_position_pct, limits.max_gross_exposure_pct) == (
        4,
        0.40,
        1.0,
    )
    assert limits.max_quote_age == timedelta(minutes=15)
    assert limits.allow_fractional is True


def test_initial_static_ew_allocation_from_cash_uses_fractional_notional_day_orders() -> None:
    result = plan(STATIC_EW_TARGETS, limits=fixture_constraints())

    assert [o.symbol for o in result.orders] == ["MTUM", "QUAL", "VLUE"]  # SHY weight 0, not held
    assert result.sells == ()
    for order in result.orders:
        assert order.side is OrderSide.BUY
        assert order.qty is None
        assert order.notional is not None
        assert order.notional == order.notional.quantize(Decimal("0.01"))
        assert order.notional >= Decimal("1.00")
        assert (order.order_type, order.time_in_force, order.extended_hours) == (
            "market",
            "day",
            False,
        )
    spent = sum(float(o.notional or 0) for o in result.orders)
    assert spent <= 5000.0 * (1 - 0.005) + 1e-9  # cash buffer kept
    assert result.buy_scale < 1.0  # weights sum to 1.0, so the buffer scales buys down
    assert spent > 4950.0


def test_trend_brake_exits_a_sleeve_and_routes_it_to_shy_sells_first() -> None:
    held = {"QUAL": Decimal("9.25"), "VLUE": Decimal("15.1"), "MTUM": Decimal("8.333333333")}
    targets = {"QUAL": 1 / 3, "VLUE": 1 / 3, "MTUM": 0.0, "SHY": 1 / 3}

    result = plan(targets, held, cash=10.0, limits=fixture_constraints())

    assert result.orders[0].symbol == "MTUM"
    assert result.orders[0].side is OrderSide.SELL
    assert result.orders[0].qty == Decimal("8.333333333")  # the whole position, exactly
    assert result.orders[0].reason == "exit"
    assert [o.side for o in result.orders] == sorted(
        (o.side for o in result.orders), key=lambda s: s is OrderSide.BUY
    )
    shy = [o for o in result.buys if o.symbol == "SHY"]
    assert len(shy) == 1
    assert shy[0].notional is not None


def test_plan_is_deterministic_and_independent_of_mapping_order() -> None:
    held = {"VLUE": Decimal("3"), "QUAL": Decimal("2.5")}
    first = plan(SAFE, held)
    second = plan(dict(reversed(list(SAFE.items()))), dict(reversed(list(held.items()))))
    assert first == second
    assert first == plan(SAFE, held)


def test_drift_threshold_avoids_churn() -> None:
    equity = 10_000.0
    held = {s: Decimal(repr(round(0.25 * equity / PRICES[s], 6))) for s in ("QUAL", "VLUE")}
    held["MTUM"] = Decimal(repr(round(0.245 * equity / PRICES["MTUM"], 6)))  # 0.5 pp drift
    cash = equity - sum(float(q) * PRICES[s] for s, q in held.items())

    result = plan(SAFE, held, cash=cash)

    assert result.orders == ()
    assert {s.reason for s in result.skipped} == {"within_drift_threshold"}


def test_below_min_trade_notional_is_skipped_with_a_reason() -> None:
    limits = constraints(drift_threshold_pct=0.001, min_trade_notional=25.0)
    held = {"QUAL": Decimal(repr(0.24 * 1000 / PRICES["QUAL"]))}  # $10 below target on $1k
    cash = 1000 - float(held["QUAL"]) * PRICES["QUAL"]
    result = plan({"QUAL": 0.25, "VLUE": 0.0, "MTUM": 0.0, "SHY": 0.0}, held, cash, limits=limits)
    assert result.orders == ()
    assert [(s.symbol, s.reason) for s in result.skipped] == [("QUAL", "below_min_trade")]


def test_non_fractionable_asset_falls_back_to_whole_shares() -> None:
    assets = dict(ASSETS, VLUE=asset("VLUE", fractionable=False))
    result = plan(SAFE, assets=assets)
    vlue = next(o for o in result.orders if o.symbol == "VLUE")
    assert vlue.notional is None
    assert vlue.qty == Decimal(int(0.25 * 5000 // PRICES["VLUE"]))
    assert vlue.fractional is False
    assert all(o.notional is not None for o in result.orders if o.symbol != "VLUE")


def test_whole_share_budget_below_one_share_is_skipped() -> None:
    assets = {s: asset(s, fractionable=False) for s in PRICES}
    result = plan({"QUAL": 0.25, "VLUE": 0.0, "MTUM": 0.0, "SHY": 0.0}, cash=600.0, assets=assets)
    assert result.orders == ()  # $150 budget < one $180 share
    assert [(s.symbol, s.reason) for s in result.skipped] == [("QUAL", "below_one_whole_share")]


def test_allow_fractional_false_forces_whole_shares_even_when_fractionable() -> None:
    result = plan(SAFE, limits=constraints(allow_fractional=False))
    assert all(o.notional is None and o.qty == o.qty.to_integral() for o in result.orders)  # type: ignore[union-attr]


def test_non_fractionable_exit_sells_whole_shares_and_reports_the_remainder() -> None:
    assets = dict(ASSETS, MTUM=asset("MTUM", fractionable=False))
    result = plan(dict(SAFE, MTUM=0.0), {"MTUM": Decimal("10.5")}, cash=4000.0, assets=assets)
    mtum = next(o for o in result.sells if o.symbol == "MTUM")
    assert mtum.qty == Decimal(10)
    assert any(
        s.symbol == "MTUM" and s.reason == "fractional_remainder_not_sellable"
        for s in result.skipped
    )


def test_cash_shortfall_scales_buys_and_never_exceeds_the_budget() -> None:
    result = plan(SAFE, cash=5000.0, reserved_cash=4000.0)
    budget = 5000.0 - 4000.0 - 0.005 * 5000.0
    assert result.buy_budget == pytest.approx(budget)
    assert result.buy_scale < 1.0
    assert sum(o.estimated_value for o in result.buys) <= budget + 1e-9


def test_cash_shortfall_reason_when_scaled_buy_falls_below_minimum() -> None:
    limits = constraints(min_trade_notional=50.0)
    result = plan(SAFE, cash=5000.0, reserved_cash=4900.0, limits=limits)
    assert result.buys == ()
    assert {s.reason for s in result.skipped} == {"cash_shortfall"}


def test_trim_above_max_position_ignores_the_drift_threshold() -> None:
    limits = constraints(drift_threshold_pct=0.05)
    held = {"QUAL": Decimal(repr(0.27 * 10_000 / PRICES["QUAL"]))}  # 27 % > 25 % max
    cash = 10_000 - float(held["QUAL"]) * PRICES["QUAL"]
    result = plan({"QUAL": 0.25, "VLUE": 0.0, "MTUM": 0.0, "SHY": 0.0}, held, cash, limits=limits)
    assert [(o.symbol, o.side, o.reason) for o in result.orders] == [
        ("QUAL", OrderSide.SELL, "trim_over_max_position")
    ]


def test_frozen_symbols_get_no_second_order_and_no_counted_proceeds() -> None:
    result = plan(SAFE, frozen_symbols=frozenset({"QUAL"}))
    assert "QUAL" not in {o.symbol for o in result.orders}
    assert ("QUAL", "already_traded_this_rebalance") in {
        (s.symbol, s.reason) for s in result.skipped
    }


def test_untradable_asset_is_skipped_with_a_reason() -> None:
    assets = dict(ASSETS, MTUM=asset("MTUM", tradable=False))
    result = plan(SAFE, assets=assets)
    assert "MTUM" not in {o.symbol for o in result.orders}
    assert ("MTUM", "asset_not_tradable") in {(s.symbol, s.reason) for s in result.skipped}


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"prices": {"QUAL": 180.0, "VLUE": 110.0}}, "missing_quote"),
        ({"positions": {"SPY": Decimal(1)}}, "unknown_position"),
        ({"positions": {"QUAL": Decimal(-1)}}, "short_position"),
        ({"positions": {"QUAL": Decimal(0)}}, "short_position"),
        ({"positions": {"QUAL": Decimal("NaN")}}, "invalid_position"),
        ({"positions": {"QUAL": 1.5}}, "invalid_position"),
        ({"cash": -1.0}, "negative_cash"),
        ({"cash": math.nan}, "negative_cash"),
        ({"cash": 0.0}, "non_positive_equity"),
        ({"assets": {"QUAL": asset("QUAL")}}, "missing_asset"),
        ({"assets": dict(ASSETS, QUAL=asset("VLUE"))}, "invalid_asset"),
        ({"targets": {}}, "invalid_targets"),
        ({"targets": dict(SAFE, QUAL=0.26)}, "invalid_targets"),
        ({"targets": dict(SAFE, SHY=0.01)}, "invalid_targets"),  # gross 0.76 > 0.75
        ({"targets": dict(SAFE, QUAL=-0.1)}, "invalid_targets"),
        ({"targets": dict(SAFE, QUAL=math.nan)}, "invalid_targets"),
        ({"targets": dict(SAFE, QUAL=True)}, "invalid_targets"),
        ({"targets": {"qual": 0.1}}, "invalid_targets"),
        ({"frozen_symbols": frozenset({"SPY"})}, "invalid_input"),
        ({"reserved_cash": -5.0}, "invalid_input"),
    ],
)
def test_invalid_or_untrustworthy_inputs_fail_closed(kwargs: dict[str, object], code: str) -> None:
    with pytest.raises(RebalanceInputError) as info:
        plan(**kwargs)  # type: ignore[arg-type]
    assert info.value.code == code


def test_too_many_non_zero_targets_fail_closed() -> None:
    limits = constraints(max_positions=2)
    with pytest.raises(RebalanceInputError, match="max_positions"):
        plan(SAFE, limits=limits)


@pytest.mark.parametrize("age", [timedelta(minutes=16), timedelta(minutes=-1)])
def test_stale_or_future_quotes_fail_closed(age: timedelta) -> None:
    with pytest.raises(RebalanceInputError) as info:
        plan_rebalance(SAFE, {}, 5000.0, quotes(age=age), constraints(), assets=ASSETS, now=NOW)
    assert info.value.code == "stale_quote"


def test_quote_needed_only_for_traded_or_held_symbols() -> None:
    prices = {s: p for s, p in PRICES.items() if s != "SHY"}  # SHY: weight 0 and not held
    assert len(plan(SAFE, prices=prices).orders) == 3


@pytest.mark.parametrize("seed", range(25))
def test_randomised_plans_respect_long_only_cash_and_alpaca_rules(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - seeded, deterministic test data
    symbols = sorted(PRICES)
    prices = {s: round(rng.uniform(20, 400), 2) for s in symbols}
    held = {
        s: Decimal(repr(round(rng.uniform(0.001, 40), 9))) for s in symbols if rng.random() < 0.6
    }
    raw = [rng.random() for _ in symbols]
    weights = {s: round(0.75 * r / sum(raw), 6) for s, r in zip(symbols, raw, strict=True)}
    weights = {s: min(w, 0.25) for s, w in weights.items()}
    if rng.random() < 0.3:
        weights[rng.choice(symbols)] = 0.0
    assets = {s: asset(s, fractionable=rng.random() < 0.7) for s in symbols}
    cash = rng.uniform(0, 3000)
    limits = constraints(drift_threshold_pct=rng.choice([0.0, 0.01]))
    if not held and cash == 0:
        cash = 100.0

    result = plan(weights, held, cash, limits=limits, assets=assets, prices=prices)

    assert result.orders == (*result.sells, *result.buys)
    assert [o.symbol for o in result.sells] == sorted(o.symbol for o in result.sells)
    assert [o.symbol for o in result.buys] == sorted(o.symbol for o in result.buys)
    for order in result.orders:
        assert (order.time_in_force, order.order_type, order.extended_hours) == (
            "day",
            "market",
            False,
        )
        assert (order.qty is None) != (order.notional is None)
        assert order.estimated_value >= limits.min_trade_notional
        if order.qty is not None:
            assert order.qty > 0
            assert -order.qty.as_tuple().exponent <= 9
            if not assets[order.symbol].fractionable:
                assert order.qty == order.qty.to_integral()
        if order.side is OrderSide.SELL:
            assert order.qty is not None
            assert order.qty <= held[order.symbol]
        else:
            assert order.notional is None or order.notional >= Decimal("1.00")
    assert sum(o.estimated_value for o in result.buys) <= result.buy_budget + 1e-9


def test_partial_sell_below_min_trade_is_skipped() -> None:
    limits = constraints(drift_threshold_pct=0.001, min_trade_notional=50.0)
    held = {"QUAL": Decimal(repr(0.26 * 2000 / PRICES["QUAL"]))}  # $20 over target on $2k
    cash = 2000 - float(held["QUAL"]) * PRICES["QUAL"]
    result = plan({"QUAL": 0.25, "VLUE": 0.0, "MTUM": 0.0, "SHY": 0.0}, held, cash, limits=limits)
    assert result.orders == ()
    assert [(s.symbol, s.side, s.reason) for s in result.skipped] == [
        ("QUAL", OrderSide.SELL, "below_min_trade")
    ]


def test_buying_power_caps_buys_but_never_values_the_account() -> None:
    """F-1251: equity and weights use true cash; buying power only caps buys."""
    held = {"VLUE": Decimal("18.181818182")}
    capped = plan(SAFE, held, cash=8000.0, buying_power=2000.0)
    uncapped = plan(SAFE, held, cash=8000.0)
    assert capped.equity == uncapped.equity == pytest.approx(10_000.0, abs=0.01)
    assert capped.allocations == uncapped.allocations
    assert capped.sells == uncapped.sells == ()
    assert capped.spendable_cash == 2000.0
    assert uncapped.spendable_cash == 8000.0
    assert capped.buy_budget == pytest.approx(2000.0 - 50.0)
    assert sum(o.estimated_value for o in capped.buys) <= capped.buy_budget + 1e-9
    margin = plan(SAFE, cash=1000.0, buying_power=4000.0)
    assert margin.spendable_cash == 1000.0  # never margin


@pytest.mark.parametrize("value", [-1.0, math.nan, math.inf, True])
def test_invalid_buying_power_fails_closed(value: object) -> None:
    with pytest.raises(RebalanceInputError) as info:
        plan(SAFE, buying_power=value)
    assert info.value.code == "invalid_input"
