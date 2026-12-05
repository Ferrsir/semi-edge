"""Synthetic native mechanics, causal candidate clocks and as-of coverage only."""

from __future__ import annotations

import copy
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from semiedge.data.calendar import TradingCalendar
from semiedge.research import price_collection as c
from semiedge.research import price_collection_coverage as coverage
from semiedge.research import price_collection_labels as labels

CAL = TradingCalendar("XNYS")
DAYS = CAL.sessions_in_range(c.START, datetime(2019, 3, 29, tzinfo=UTC).date())


def make_tape(p):
    return labels.build_tape(
        p, source_identities=dict.fromkeys(c.SYMBOLS, "a" * 64), cost_artifact_sha256="b" * 64
    )


def synthetic_frames(n=650):
    x = np.arange(n, dtype=float)
    close = 100.0 + 0.04 * x + 1.5 * np.sin(x / 8)
    frame = pd.DataFrame(
        {
            "open": close.copy(),
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": np.full(n, 100_000.0),
        },
        index=pd.DatetimeIndex(DAYS[:n], name="session", dtype="datetime64[ns]"),
    )
    return {s: frame.copy() for s in c.SYMBOLS}


@pytest.fixture(scope="module")
def prepared():
    return c.prepare(synthetic_frames(), end=DAYS[649])


def core_candidate(prepared):
    return next(
        row
        for row in prepared.candidates
        if row.member == c.MEMBERS[0] and row.index > 210 and row.index < 300
    )


def bar(prepared, symbol, i, opening, high, low, close):  # noqa: PLR0917 - explicit OHLC fixture
    values = (opening, high, low, close)
    for name, value in zip(("open", "high", "low", "close"), values, strict=True):
        prepared.frames[symbol].loc[pd.Timestamp(prepared.sessions[i]), name] = value
        if symbol in prepared.core_features:
            prepared.core_features[symbol].loc[pd.Timestamp(prepared.sessions[i]), name] = value
    for container, names in (
        (prepared.daily, ("o", "h", "lo", "c")),
        (prepared.dip_panel, ("o", "h", "lo", "c")),
    ):
        if symbol in container.c:
            for name, value in zip(names, values, strict=True):
                getattr(container, name)[symbol][i] = value


def test_full_fixed_registry_and_native_member_signals(prepared):
    assert {row.member for row in prepared.candidates} == set(c.MEMBERS)
    assert len(c.U16) == 16
    assert len(c.U80) == 80
    assert all(
        row.decision_at == CAL.session_close(row.session) + timedelta(minutes=15)
        for row in prepared.candidates
    )
    assert all(row.information_start == CAL.session_open(c.START) for row in prepared.candidates)
    assert all(row.values is None or len(row.values) == 7 for row in prepared.candidates)
    # T1 is still the original weekly top three, not a fitted ranking.
    for day in {row.session for row in prepared.candidates if row.member == c.MEMBERS[2]}:
        assert (
            sum(row.session == day and row.member == c.MEMBERS[2] for row in prepared.candidates)
            <= 3
        )


def test_missing_source_unknown_identity_and_aliases_refuse(prepared):
    frames = synthetic_frames()
    del frames["SPY"]
    with pytest.raises(ValueError, match="inventory"):
        c.prepare(frames, end=DAYS[649])
    original = core_candidate(prepared)
    with pytest.raises(ValueError, match="identity"):
        replace(original, member="unregistered")
    with pytest.raises(ValueError, match="identity"):
        replace(original, symbol="SPY.")


def test_source_future_poison_and_prefix_do_not_change_prior_candidates(prepared):
    frames = synthetic_frames()
    for frame in frames.values():
        frame.iloc[500:, :4] *= 2
    poisoned = c.prepare(frames, end=DAYS[649])
    prefix = c.prepare(synthetic_frames(), end=DAYS[499])
    expected = tuple(row for row in prepared.candidates if row.index <= 499)
    assert tuple(row for row in poisoned.candidates if row.index <= 499) == expected
    assert prefix.candidates == expected


def test_core_stop_first_and_cost_reconciliation(prepared):
    p = copy.deepcopy(prepared)
    candidate = core_candidate(p)
    bar(
        p,
        candidate.symbol,
        candidate.index + 1,
        candidate.close,
        candidate.target + 1,
        candidate.stop - 1,
        candidate.close,
    )
    result = labels.simulate(p, candidate)
    assert result.status == "completed"
    assert result.reason == "stop"
    assert result.exit_raw == candidate.stop
    assert result.gross_pnl - result.slippage - result.fees == pytest.approx(result.net_pnl)
    assert result.label_available_at == CAL.session_close(
        p.sessions[candidate.index + 1]
    ) + timedelta(minutes=15)
    assert result.quantity * (result.entry_fill - candidate.stop) <= 50.0 + 1e-8
    assert result.quantity * result.entry_fill <= 1250.0 + 1e-8


def test_cap_expires_full_size_and_stress_is_per_side(prepared):
    p = copy.deepcopy(prepared)
    candidate = core_candidate(p)
    bar(
        p,
        candidate.symbol,
        candidate.index + 1,
        candidate.close * 2,
        candidate.close * 2 + 1,
        candidate.close * 2 - 1,
        candidate.close * 2,
    )
    result = labels.simulate(p, candidate)
    assert result.reason == "entry_over_risk_cap"
    assert result.profitable is None
    p = copy.deepcopy(prepared)
    bar(
        p,
        candidate.symbol,
        candidate.index + 1,
        candidate.close,
        candidate.target + 1,
        candidate.stop - 1,
        candidate.close,
    )
    base, stress = labels.simulate(p, candidate), labels.simulate(p, candidate, bps=20)
    assert stress.status == "completed"
    assert stress.slippage == pytest.approx(
        stress.quantity * (stress.entry_raw + stress.exit_raw) * 0.002
    )
    assert stress.net_pnl < base.net_pnl


@pytest.mark.parametrize("member", c.MEMBERS)
def test_missing_entry_path_stays_unscorable(prepared, member):
    p = copy.deepcopy(prepared)
    candidate = next(row for row in p.candidates if row.member == member and row.index > 210)
    bar(p, candidate.symbol, candidate.index + 1, np.nan, np.nan, np.nan, np.nan)
    result = labels.simulate(p, candidate)
    assert result.status == "unscorable"
    assert result.profitable is None
    assert result.reason == "missing_entry_bar"


def test_final_session_entry_is_censored_without_invented_fill(prepared):
    p = copy.deepcopy(prepared)
    original = core_candidate(p)
    candidate = replace(
        original,
        index=len(p.sessions) - 1,
        session=p.sessions[-1],
        decision_at=CAL.session_close(p.sessions[-1]) + timedelta(minutes=15),
    )
    p.candidates = (candidate,)
    result = labels.simulate(p, candidate)
    assert result.status == "censored"
    assert result.reason == "unfillable_end_of_data"
    assert result.profitable is None
    assert result.quantity is None


def test_tape_retains_overlaps_and_original_source_identity(prepared):
    tape = make_tape(prepared)
    assert len(tape) == len(prepared.candidates)
    assert any(row["disposition"] == "native_overlap" for row in tape)
    assert all(row["base"] is None for row in tape if row["disposition"] == "native_overlap")
    assert all(
        row["research_earnings_waiver"] == (row["candidate"]["member"] != c.MEMBERS[0])
        for row in tape
    )
    report = coverage.coverage(tape)
    assert not report["model_fit_performed"]
    assert not report["model_ready"]
    assert report["folds"][-1]["end"] == coverage.EVALUATION_END.astimezone(UTC).isoformat()
    p = copy.deepcopy(prepared)
    p.candidates = p.candidates[1:]
    with pytest.raises(ValueError, match="source candidate"):
        make_tape(p)


def synthetic_training(counts, positives=None):
    rows = []
    day = datetime(2018, 1, 4, tzinfo=UTC)
    for member, count in zip(c.MEMBERS, counts, strict=True):
        for i in range(count):
            rows.append(
                {
                    "candidate": {
                        "member": member,
                        "event_id": f"{member}:{i}",
                        "decision_at": day,
                    },
                    "disposition": "admitted",
                    "base": {
                        "observed_at": day + timedelta(days=5),
                        "label_available_at": day + timedelta(days=5),
                        "status": "completed",
                        "profitable": (i % 2 == 0) if positives is None else i < positives,
                    },
                }
            )
    return rows


@pytest.mark.parametrize(
    ("counts", "expected_pool", "met"),
    [
        ((99, 1000, 0), 1000, True),
        ((100, 899, 0), 999, False),
        ((100, 900, 0), 1000, True),
        ((99, 99, 99), 0, False),
    ],
)
def test_member_exclusion_and_frozen_pooled_minima(counts, expected_pool, met):
    fold = coverage._fold(
        synthetic_training(counts),
        coverage.EVALUATION_START,
        coverage.EVALUATION_START.replace(month=4),
    )
    assert fold["pooled_training_labels"] == expected_pool
    assert fold["count_gates_met"] is met
    assert (c.MEMBERS[0] in fold["included_members"]) is (counts[0] >= 100)


def test_class_floor_and_future_class_invariance():
    rows = synthetic_training((1000, 0, 0), positives=99)
    quarter, end = coverage.EVALUATION_START, coverage.EVALUATION_START.replace(month=4)
    initial = coverage._fold(rows, quarter, end)
    assert not initial["count_gates_met"]
    cutoff = datetime.fromisoformat(initial["embargo_cutoff"])
    for row in rows:
        row["base"]["observed_at"] = cutoff
        row["base"]["label_available_at"] = cutoff
    a = coverage._fold(rows, quarter, end)
    for row in rows:
        row["base"]["profitable"] = not row["base"]["profitable"]
    assert coverage._fold(rows, quarter, end) == a
    assert a["members"][c.MEMBERS[0]]["counts"]["outcome_unavailable_at_cutoff"] == 1000


def test_completed_outcome_cannot_hide_inconsistent_cashflow_or_class(prepared):
    p = copy.deepcopy(prepared)
    candidate = core_candidate(p)
    bar(
        p,
        candidate.symbol,
        candidate.index + 1,
        candidate.close,
        candidate.target + 1,
        candidate.stop - 1,
        candidate.close,
    )
    result = labels.simulate(p, candidate)
    with pytest.raises(ValueError, match="reconcile"):
        labels.NativeOutcome(**{**asdict(result), "profitable": not result.profitable})
    with pytest.raises(ValueError, match="reconcile"):
        labels.NativeOutcome(**{**asdict(result), "quantity": result.quantity + 1})


def flat_native_path(p, candidate):
    first = candidate.index + 1
    for i in range(first, len(p.sessions)):
        bar(
            p,
            candidate.symbol,
            i,
            candidate.close,
            candidate.close + 0.01,
            candidate.close - 0.01,
            candidate.close,
        )
    if candidate.symbol in p.dip_panel.sma5:
        p.dip_panel.sma5[candidate.symbol][first:] = candidate.close + 1
    p.daily.atr[candidate.symbol][first:] = 2.0
    if candidate.symbol in p.core_features:
        p.core_features[candidate.symbol].loc[pd.Timestamp(p.sessions[first]) :, "sma200"] = (
            candidate.close - 1
        )
        p.core_features[candidate.symbol].loc[pd.Timestamp(p.sessions[first]) :, "atr14"] = 2.0
    return first


@pytest.mark.parametrize(
    ("member", "exit_reason"),
    [
        (c.MEMBERS[1], "bounce"),
        (c.MEMBERS[1], "time"),
        (c.MEMBERS[2], "trail"),
        (c.MEMBERS[2], "time"),
    ],
)
def test_completed_stock_native_exit_paths(prepared, member, exit_reason):
    p = copy.deepcopy(prepared)
    candidate = next(row for row in p.candidates if row.member == member and row.index > 270)
    first = flat_native_path(p, candidate)
    if exit_reason == "bounce":
        p.dip_panel.sma5[candidate.symbol][first] = candidate.close - 1
        expected = first + 1
    elif member == c.MEMBERS[1]:
        expected = first + 3
    elif exit_reason == "trail":
        bar(
            p,
            candidate.symbol,
            first,
            candidate.close,
            candidate.close + 11,
            candidate.close - 0.01,
            candidate.close + 10,
        )
        bar(
            p,
            candidate.symbol,
            first + 1,
            candidate.close + 3,
            candidate.close + 4,
            candidate.close + 2,
            candidate.close + 3,
        )
        expected = first + 2
    else:
        expected = first + 120
    result = labels.simulate(p, candidate)
    assert result.status == "completed"
    assert result.reason == exit_reason
    assert result.exit_index == expected
    assert result.exit_fill == pytest.approx(result.exit_raw * 0.999)
    assert result.profitable is (result.net_pnl > 0)


@pytest.mark.parametrize("member", c.MEMBERS)
def test_missing_held_bar_after_valid_fill_is_not_a_label(prepared, member):
    p = copy.deepcopy(prepared)
    candidate = next(row for row in p.candidates if row.member == member and row.index > 270)
    first = flat_native_path(p, candidate)
    bar(p, candidate.symbol, first + 1, np.nan, np.nan, np.nan, np.nan)
    result = labels.simulate(p, candidate)
    assert result.reason == "missing_held_bar"
    assert result.entry_index == first
    assert result.profitable is None


@pytest.mark.parametrize("member", [c.MEMBERS[1], c.MEMBERS[2]])
def test_stock_gap_stop_and_invalid_entry_cancel(prepared, member):
    p = copy.deepcopy(prepared)
    candidate = next(row for row in p.candidates if row.member == member and row.index > 270)
    first = flat_native_path(p, candidate)
    bar(
        p,
        candidate.symbol,
        first + 1,
        candidate.stop - 1,
        candidate.stop,
        candidate.stop - 2,
        candidate.stop - 1,
    )
    result = labels.simulate(p, candidate)
    assert result.reason == "stop_gap"
    assert result.exit_raw == candidate.stop - 1
    bar(
        p,
        candidate.symbol,
        first,
        candidate.stop - 1,
        candidate.stop,
        candidate.stop - 2,
        candidate.stop - 1,
    )
    result = labels.simulate(p, candidate)
    assert result.reason == "invalid_native_entry"
    assert result.profitable is None


@pytest.mark.parametrize(
    "reason", ["entry_through_level", "target_gap", "next_session_trail", "open_at_end_of_data"]
)
def test_core_recovery_target_trail_and_censoring(prepared, reason):
    p = copy.deepcopy(prepared)
    candidate = core_candidate(p)
    first = flat_native_path(p, candidate)
    if reason == "entry_through_level":
        bar(
            p,
            candidate.symbol,
            first,
            candidate.stop - 1,
            candidate.stop,
            candidate.stop - 2,
            candidate.stop - 1,
        )
    elif reason == "target_gap":
        bar(
            p,
            candidate.symbol,
            first + 1,
            candidate.target + 1,
            candidate.target + 2,
            candidate.target,
            candidate.target + 1,
        )
    elif reason == "next_session_trail":
        bar(
            p,
            candidate.symbol,
            first,
            candidate.close,
            candidate.close + 6,
            candidate.close - 2,
            candidate.close + 5,
        )
        bar(
            p,
            candidate.symbol,
            first + 1,
            candidate.close + 5,
            candidate.close + 6,
            candidate.close - 2,
            candidate.close + 5,
        )
    result = labels.simulate(p, candidate)
    if reason == "open_at_end_of_data":
        assert result.reason == reason
        assert result.status == "censored"
        assert result.profitable is None
    elif reason == "next_session_trail":
        assert result.reason == "stop"
        assert result.exit_index == first + 1
        assert result.exit_raw == candidate.close - 1
    else:
        assert result.reason == reason
        assert result.exit_index == first + 1


def test_gapped_source_and_mutated_derived_panels_fail_closed(prepared):
    frames = synthetic_frames()
    missing_day = DAYS[230]
    frames["SPY"] = frames["SPY"].drop(pd.Timestamp(missing_day))
    p = c.prepare(frames, end=DAYS[649])
    assert p.validation["SPY"]["missing"] == 1
    assert all(row.values is None for row in p.candidates if 230 <= row.index < 430)
    tape = make_tape(p)
    unknown = [r for r in tape if r["disposition"] == "unknown_shadow"]
    assert all(
        r["candidate"]["decision_at"] >= CAL.session_close(missing_day) + timedelta(minutes=15)
        for r in unknown
    )
    normal = make_tape(prepared)
    altered = copy.deepcopy(prepared)
    for values in altered.daily.lo.values():
        values[300:] = 0.0
    assert make_tape(altered) == normal
    assert all(row["cost_artifact_sha256"] == "b" * 64 for row in normal)
    assert all(row["symbol_source_sha256"] == "a" * 64 for row in normal)
