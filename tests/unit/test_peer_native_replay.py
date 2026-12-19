"""Executable counterfactual/account fixtures only; no vendor observations or real fit."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from test_peer_earnings_engine import candidate

from semiedge.backtest.core_exposure import BaselineReplay
from semiedge.backtest.core_exposure import replay as etf_replay
from semiedge.config.loader import load_backtest_settings, load_risk_profile
from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6
from semiedge.research import peer_meta_evaluation as meta
from semiedge.research import peer_native_accounts as accounts
from semiedge.research import peer_native_inputs as inputs
from semiedge.research import peer_native_replay as native

CAL = TradingCalendar("XNYS")
DAY = date(2024, 1, 8)
DAYS = CAL.sessions_in_range(date(2023, 1, 3), date(2024, 1, 18))
INDEX = DAYS.index(DAY)


@pytest.fixture(autouse=True)
def synthetic_sparse_model_environment(monkeypatch):
    # These are account-adapter tests, with fewer than1000 synthetic rows and
    # no model fit. They must also run in default CI without optional sklearn.
    monkeypatch.setattr(meta.filter_model, "_environment", lambda: (None, {"fixture": "synthetic"}))


def source():
    result = {}
    for symbol in ("NVDA", "AMD", "INTC", "SMH", "SPY", "QQQ", "IWM"):
        result[symbol] = h6.Bars(
            np.full(len(DAYS), 100.0),
            np.full(len(DAYS), 101.0),
            np.full(len(DAYS), 99.0),
            np.full(len(DAYS), 100.0),
            np.full(len(DAYS), 1e6),
        )
    result["NVDA"].close[INDEX] = 105.0
    result["NVDA"].high[INDEX] = 106.0
    set_bar(result["AMD"], INDEX + 5, 108.0)
    return result


def set_bar(b, i, price):
    b.open[i] = b.close[i] = price
    b.high[i], b.low[i] = price + 1, price - 1


@pytest.fixture
def setup(config_dir):
    bars = source()
    population = inputs.prepare([candidate(DAY)], bars, DAYS)
    return (
        bars,
        population,
        load_risk_profile(config_dir, "5k"),
        load_backtest_settings(config_dir).costs,
    )


def run(setup, end=INDEX + 5, expense=0.0):
    bars, population, risk, costs = setup
    return native.run_account(
        population,
        [o.decision.event_id for o in population.opportunities],
        bars,
        DAYS,
        account_sessions=DAYS[INDEX : end + 1],
        risk=risk,
        costs=costs,
        expenses=[expense] * len(DAYS[INDEX : end + 1]),
    )


def test_causal_opportunities_do_not_consult_future_prices_or_missing_exits(setup):
    bars, population, *_ = setup
    for b in bars.values():
        for field in h6.FIELDS:
            getattr(b, field)[INDEX + 1 :] = np.nan
    assert inputs.prepare([candidate(DAY)], bars, DAYS) == population
    o = population.opportunities[0]
    assert o.decision.information_start <= CAL.session_open(DAYS[INDEX - 20])
    assert o.decision.features_available_at == o.observation.decision_at


def test_dedup_has_no_feature_fallback():
    bars = source()
    bars["INTC"].close[INDEX] = np.nan
    population = inputs.prepare([candidate(DAY), candidate(DAY, announcer="INTC")], bars, DAYS)
    assert not population.opportunities
    assert {d.status for d in population.dispositions} == {
        "missing_or_invalid_feature",
        "duplicate_peer_decision",
    }


def test_native_labels_are_own_counterfactual_round_trips_not_sector_returns(setup):
    bars, population, risk, costs = setup
    set_bar(bars["SMH"], INDEX + 5, 200.0)
    (label,) = native.isolated_labels(population, bars, DAYS, risk, costs)
    account = run(setup)
    assert label.scope == "isolated_executable_counterfactual"
    assert label.label.profitable
    assert label.net_return == account.cash / 5000 - 1
    assert label.label.outcome_end == CAL.session_close(DAYS[INDEX + 5])
    assert label.label.label_available_at == label.label.outcome_end + timedelta(minutes=15)
    assert [e["clock"] for e in account.events if e.get("side")] == ["open", "close"]


@pytest.mark.parametrize("cost", [10.0, 20.0])
def test_fill_caps_and_costs_use_same_frozen_settings(setup, cost):
    bars, population, risk, costs = setup
    setup = (bars, population, risk, costs.model_copy(update={"slippage_bps": cost}))
    account = run(setup)
    buy = next(e for e in account.events if e.get("side") == "buy")
    assert buy["price"] == pytest.approx(100 * (1 + cost / 10000))
    assert buy["qty"] * (buy["price"] - buy["stop"]) <= 50
    assert buy["qty"] * buy["price"] <= 1250
    assert buy["event_id"] == population.opportunities[0].decision.event_id


def test_unfillable_gap_does_not_become_negative_training_label(setup):
    bars, population, risk, costs = setup
    set_bar(bars["AMD"], INDEX + 1, 200.0)
    (result,) = native.isolated_labels(population, bars, DAYS, risk, costs)
    assert result.disposition == "unfilled"
    assert result.label is result.net_return is None
    assert any(e["reason"] == "entry_over_risk_cap" for e in run(setup).events)


def test_future_information_start_forgery_is_rejected_even_with_same_values(setup):
    bars, population, risk, costs = setup
    o = population.opportunities[0]
    forged = replace(o, decision=replace(o.decision, information_start=o.decision.decision_at))
    with pytest.raises(ValueError, match="causal source"):
        native.run_account(
            replace(population, opportunities=(forged,)),
            [o.decision.event_id],
            bars,
            DAYS,
            account_sessions=DAYS[INDEX : INDEX + 6],
            risk=risk,
            costs=costs,
            expenses=[0.0] * 6,
        )


def test_prefix_account_equity_is_invariant_to_future_outcome(setup):
    prefix = run(setup, end=INDEX + 2)
    bars = setup[0]
    set_bar(bars["AMD"], INDEX + 5, 200.0)
    assert run(setup, end=INDEX + 2).curve == prefix.curve


def test_tied_native_pnl_is_not_positive(setup):
    bars, population, risk, costs = setup
    set_bar(bars["AMD"], INDEX + 5, 100 * 1.001 / 0.999)
    (outcome,) = native.isolated_labels(population, bars, DAYS, risk, costs)
    assert outcome.net_return == 0.0
    assert not outcome.label.profitable


def test_matching_smh_does_not_raise_single_position_ceiling(setup):
    bars, population, risk, costs = setup
    acc = run(setup)
    buy = next(e for e in acc.events if e.get("side") == "buy")
    buy["qty"] = 20  # synthetic reference that cannot fit unchanged SMH25% cap
    _, ctx = context(population)
    curve, reason = accounts.smh_curve(acc, bars, DAYS, ctx, risk=risk, costs=costs)
    assert curve is None
    assert reason == "smh_matching_exceeds_unchanged_capital_or_position_cap"


def test_stop_first_native_label_uses_conservative_session_clock(setup):
    bars, population, risk, costs = setup
    bars["AMD"].low[INDEX + 1], bars["AMD"].high[INDEX + 1] = 90.0, 130.0
    (result,) = native.isolated_labels(population, bars, DAYS, risk, costs)
    account = run(setup)
    sell = next(e for e in account.events if e.get("side") == "sell")
    assert sell["reason"] == "stop"
    assert sell["clock"] == "intrabar"
    assert result.label.outcome_end == CAL.session_close(DAYS[INDEX + 1])
    assert not result.label.profitable


def test_entry_through_level_waits_for_next_open(setup):
    bars, *_ = setup
    set_bar(bars["AMD"], INDEX + 1, 90.0)
    account = run(setup)
    sell = next(e for e in account.events if e.get("side") == "sell")
    assert sell["reason"] == "entry_through_level"
    assert sell["session"] == DAYS[INDEX + 2].isoformat()


def test_missing_held_path_blocks_account_and_remains_unlabelled(setup):
    bars, population, risk, costs = setup
    for field in h6.FIELDS:
        getattr(bars["AMD"], field)[INDEX + 2] = np.nan
    with pytest.raises(native.NativeAccountingUnavailableError):
        run(setup)
    (result,) = native.isolated_labels(population, bars, DAYS, risk, costs)
    assert result.disposition == "missing_outcome"
    assert result.label is None


def test_incomplete_hold_never_creates_training_outcome(setup):
    bars, population, risk, costs = setup
    short = {s: h6.Bars(*(getattr(b, k)[: INDEX + 2] for k in h6.FIELDS)) for s, b in bars.items()}
    (result,) = native.isolated_labels(population, short, DAYS[: INDEX + 2], risk, costs)
    assert result.disposition == "incomplete"
    assert result.label is None


def test_data_expenses_are_debited_once_and_can_block_entries(setup):
    regular, debited = run(setup), run(setup, expense=0.1)
    assert regular.cash - debited.cash == pytest.approx(0.6)
    assert not any(e.get("side") == "buy" for e in run(setup, expense=60.0).events)


def test_drawdown_latch_survives_recovery_and_daily_loss_clears(setup):
    bars, population, risk, costs = setup
    later = candidate(DAYS[INDEX + 1])
    second = inputs.prepare([later], bars, DAYS).opportunities[0]
    for cash, expected in ((4700.0, False), (4900.0, True)):
        acc = native._NativeAccount(
            [*population.opportunities, second],
            [o.decision.event_id for o in (*population.opportunities, second)],
            risk,
            costs,
        )
        acc.cash = cash
        for j in (INDEX, INDEX + 1):
            if j == INDEX + 1 and cash == 4700.0:
                acc.cash = 6000.0
            acc.step(
                DAYS[j],
                native.rows_at(bars, j),
                {s: native.atr_at(b, j) for s, b in bars.items()},
                0.0,
            )
            if j == INDEX:
                assert not acc.entries
        assert bool(acc.entries) == expected


def context(population, expense=0.0):
    start = datetime(2024, 1, 1, tzinfo=ZoneInfo("America/New_York"))
    end = start.replace(day=18)
    selection = meta.walk_forward(
        population.decisions,
        [],
        start,
        end,
        population.feature_exclusions,
        source_population_sha256=population.source_population_sha256,
    )
    days = tuple(CAL.sessions_in_range(start.date(), end.date() - timedelta(days=1)))
    return selection, meta.ComparisonContext(
        selection_sha256=selection["selection_sha256"],
        decision_population_sha256=selection["decision_population_sha256"],
        source_manifest_sha256="1" * 64,
        specification_sha256="2" * 64,
        risk_profile_sha256="3" * 64,
        costs_sha256="4" * 64,
        transaction_cost_bps=10,
        initial_equity=5000.0,
        sessions=days,
        daily_data_expense=(expense,) * len(days),
    )


@pytest.mark.parametrize("bps", [10.0, 20.0])
def test_seven_arm_comparison_uses_native_curves_and_retains_abstention(setup, bps):
    bars, population, risk, costs = setup
    selection, ctx = context(population, 0.01)
    costs = costs.model_copy(update={"slippage_bps": bps})
    ctx = ctx.model_copy(update={"transaction_cost_bps": int(bps)})
    report = accounts.replay_comparison(
        population, selection, ctx, bars, DAYS, risk=risk, costs=costs, labels=[]
    )
    assert not report["unavailable"]
    assert report["report"]["accounts"]["binding"] == "matched_selection_and_period"
    assert report["curves"]["logistic"].selected_event_ids == ()
    assert report["curves"]["logistic"].gross_exposure == (0.0,) * len(ctx.sessions)
    assert report["curves"]["cash"].equity[-1] == 5000.0
    assert report["curves"]["rules"].transaction_costs != (0.0,) * len(ctx.sessions)


def test_intrabar_smh_price_is_unavailable_instead_of_same_day_close(setup):
    bars, population, risk, costs = setup
    bars["AMD"].low[INDEX + 1] = 90.0
    selection, ctx = context(population)
    result = accounts.replay_comparison(
        population, selection, ctx, bars, DAYS, risk=risk, costs=costs, labels=[]
    )
    assert result["report"] is None
    assert result["unavailable"] == {"smh": "smh_intrabar_exit_clock_unknown"}
    assert "rules" in result["curves"]


def test_zero_expense_etf_adapter_equals_unchanged_replay(setup):
    bars, population, risk, costs = setup
    _, ctx = context(population)
    curve = accounts.etf_curve(bars, DAYS, ctx, risk=risk, costs=costs)
    frames = {
        s: pd.DataFrame(
            {k: getattr(bars[s], k) for k in h6.FIELDS},
            index=pd.DatetimeIndex(DAYS, name="session", dtype="datetime64[ns]"),
        )
        for s in ("SPY", "QQQ", "IWM")
    }
    expected = etf_replay(frames, ctx.sessions[0], ctx.sessions[-1], risk, costs)
    assert curve.equity[1:] == tuple(r["equity"] for r in expected["equity_curve"])


def test_wrong_risk_or_fee_settings_and_tampered_feature_population_refuse(setup):
    bars, population, risk, costs = setup
    with pytest.raises(ValueError, match="unchanged 5k"):
        native.validate_settings(risk.model_copy(update={"max_positions": 2}), costs)
    with pytest.raises(ValueError, match="zero fixed fees"):
        native.validate_settings(risk, costs.model_copy(update={"commission_per_order": 1.0}))
    o = population.opportunities[0]
    altered = replace(o, decision=replace(o.decision, values=(-10.0, *o.decision.values[1:])))
    bad = inputs.NativePopulation((altered,), population.dispositions, population.candidates)
    selection, ctx = context(population)
    with pytest.raises(ValueError, match="population"):
        accounts.replay_comparison(
            bad, selection, ctx, bars, DAYS, risk=risk, costs=costs, labels=[]
        )


def test_full_sample_partial_quarter_keeps_frozen_november_end():
    from semiedge.research.peer_filter import Decision

    zone = ZoneInfo("America/New_York")
    start = datetime(2026, 10, 1, tzinfo=zone)
    end = datetime(2026, 11, 28, tzinfo=zone)
    before = Decision(
        "in-window",
        "peer_earnings_v1",
        CAL.session_close(date(2026, 11, 27)) + timedelta(minutes=15),
        start,
        start,
        (1.0,) * 8,
    )
    after = replace(
        before,
        event_id="out-of-window",
        decision_at=CAL.session_close(date(2026, 11, 30)) + timedelta(minutes=15),
    )
    result = meta.walk_forward([before, after], [], start, end, source_population_sha256="a" * 64)
    assert [r["event_id"] for r in result["decisions"]] == ["in-window"]
    assert datetime.fromisoformat(result["folds"][0]["end"]) == end
    assert (
        result["folds"][0]["fit_cutoff"]
        == meta.filter_model._boundaries(start)[1].astimezone(ZoneInfo("UTC")).isoformat()
    )


def test_missing_entry_data_is_missing_outcome_not_an_executable_no_fill(setup):
    bars, population, risk, costs = setup
    for field in h6.FIELDS:
        getattr(bars["AMD"], field)[INDEX + 1] = np.nan
    (result,) = native.isolated_labels(population, bars, DAYS, risk, costs)
    assert result.disposition == "missing_outcome"
    assert result.label is None


@pytest.mark.parametrize("field", ["high", "low", "close"])
def test_malformed_partial_entry_bar_refuses_before_any_label(setup, field):
    bars, population, risk, costs = setup
    getattr(bars["AMD"], field)[INDEX + 1] = np.nan
    with pytest.raises(ValueError, match="cleaned complete rows"):
        native.isolated_labels(population, bars, DAYS, risk, costs)
    acc = native._NativeAccount(
        population.opportunities,
        [o.decision.event_id for o in population.opportunities],
        risk,
        costs,
    )
    acc.step(
        DAY, native.rows_at(bars, INDEX), {s: native.atr_at(b, INDEX) for s, b in bars.items()}, 0.0
    )
    with pytest.raises(native.NativeAccountingUnavailableError, match="entry bar missing"):
        acc.step(
            DAYS[INDEX + 1],
            native.rows_at(bars, INDEX + 1),
            {s: native.atr_at(b, INDEX + 1) for s, b in bars.items()},
            0.0,
        )
    assert not any(e.get("side") == "buy" for e in acc.events)


def test_trailing_stop_ratchets_at_close_and_only_protects_the_next_session(setup):
    bars, *_ = setup
    b = bars["AMD"]
    b.open[INDEX + 1], b.close[INDEX + 1] = 100.0, 110.0
    b.low[INDEX + 1], b.high[INDEX + 1] = 99.0, 111.0
    acc = run(setup)
    sell = next(e for e in acc.events if e.get("side") == "sell")
    assert sell["reason"] == "stop_gap"
    assert sell["session"] == DAYS[INDEX + 2].isoformat()


def test_simultaneous_peers_rank_and_smh_cap_refusal_arise_from_native_fills(setup):
    bars, _, risk, costs = setup
    for symbol in ("AMAT", "LRCX", "CDNS", "SNPS"):
        bars[symbol] = source()["SPY"]
    candidates = [
        candidate(DAY, "NVDA", "INTC"),
        candidate(DAY),
        candidate(DAY, "AMAT", "LRCX"),
        candidate(DAY, "CDNS", "SNPS"),
    ]
    population = inputs.prepare(candidates, bars, DAYS)
    acc = run((bars, population, risk, costs))
    buys = [e["symbol"] for e in acc.events if e.get("side") == "buy"]
    assert buys == ["AMD", "INTC", "LRCX"]
    assert any(
        e["symbol"] == "SNPS" and "max_positions" in e.get("reasons", ()) for e in acc.events
    )
    _, ctx = context(population)
    matched, reason = accounts.smh_curve(acc, bars, DAYS, ctx, risk=risk, costs=costs)
    assert matched is None
    assert reason == "smh_matching_exceeds_unchanged_capital_or_position_cap"


def test_full_source_boundary_refuses_fallback_announcer_or_unusable_receipt(setup):
    bars, population, risk, costs = setup
    full = inputs.prepare([candidate(DAY), candidate(DAY, announcer="INTC")], bars, DAYS)
    forged = replace(full, opportunities=population.opportunities)
    with pytest.raises(ValueError, match=r"source.*selection"):
        native.isolated_labels(forged, bars, DAYS, risk, costs)
    unusable = inputs.prepare([candidate(DAY, usable=False)], bars, DAYS)
    forged = replace(unusable, opportunities=population.opportunities)
    with pytest.raises(ValueError, match=r"source.*selection"):
        native.isolated_labels(forged, bars, DAYS, risk, costs)


def test_native_and_model_exclusion_audits_must_agree(setup):
    bars, _, risk, costs = setup
    population = inputs.prepare([candidate(DAY, usable=False)], bars, DAYS)
    selection, ctx = context(population)
    selection["common_feature_exclusions"] = []
    selection["selection_sha256"] = meta._digest(
        {k: v for k, v in selection.items() if k != "selection_sha256"}
    )
    ctx = ctx.model_copy(update={"selection_sha256": selection["selection_sha256"]})
    with pytest.raises(ValueError, match="exclusion audit"):
        accounts.replay_comparison(
            population, selection, ctx, bars, DAYS, risk=risk, costs=costs, labels=[]
        )


def test_same_peer_later_announcement_cannot_replace_held_lot_or_extend_exit(setup):
    bars, _, risk, costs = setup
    population = inputs.prepare(
        [candidate(DAY), candidate(DAYS[INDEX + 2], announcer="INTC")], bars, DAYS
    )
    acc = run((bars, population, risk, costs))
    buys = [e for e in acc.events if e.get("side") == "buy"]
    sells = [e for e in acc.events if e.get("side") == "sell"]
    assert len(buys) == len(sells) == 1
    assert buys[0]["event_id"] == sells[0]["event_id"]
    assert sells[0]["session"] == DAYS[INDEX + 5].isoformat()
    blocked = next(e for e in acc.events if e["reason"] == "held_overlap")
    assert blocked["event_id"] != buys[0]["event_id"]


def test_broken_model_environment_still_blocks_account_reporting(setup, monkeypatch):
    bars, population, risk, costs = setup
    monkeypatch.setattr(
        meta.filter_model, "_environment", lambda: ("research_dependency_unavailable", {})
    )
    selection, ctx = context(population)
    with pytest.raises(ValueError, match="reportable"):
        accounts.replay_comparison(
            population, selection, ctx, bars, DAYS, risk=risk, costs=costs, labels=[]
        )


def test_source_population_binding_retains_unselected_announcer(setup):
    bars, population, risk, costs = setup
    full = inputs.prepare([candidate(DAY), candidate(DAY, announcer="INTC")], bars, DAYS)
    population = inputs.prepare(
        [c for c in full.candidates if c.observation == full.opportunities[0].observation],
        bars,
        DAYS,
    )
    # Dedup winners/features are identical, but the declared source population differs.
    assert full.decisions == population.decisions
    assert full.source_population_sha256 != population.source_population_sha256
    selection, ctx = context(full)
    with pytest.raises(ValueError, match="full source population"):
        accounts.replay_comparison(
            population, selection, ctx, bars, DAYS, risk=risk, costs=costs, labels=[]
        )
    reversed_source = inputs.prepare(list(reversed(full.candidates)), bars, DAYS)
    assert reversed_source.source_population_sha256 == full.source_population_sha256


def test_native_and_etf_accounts_inherit_the_causal_open_sequence(setup):
    # #281: neither adapter may re-implement the open; they inherit BaselineReplay's ordering
    # (open-clock exits, entries, then intrabar) and its explicit fill clocks.
    for name in ("open_session", "protect", "sell"):
        assert getattr(native._NativeAccount, name) is getattr(BaselineReplay, name)
    account = run(setup)
    fills = [e for e in account.events if e.get("side")]
    assert fills
    assert all(e["clock"] in ("open", "intrabar", "close") for e in fills)
