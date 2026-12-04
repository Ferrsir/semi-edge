"""Shared populations, chronology and account comparisons on synthetic evidence only."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date, timedelta

import pytest
from pydantic import ValidationError
from test_peer_filter import START, decision, training

from semiedge.data.calendar import TradingCalendar
from semiedge.research import peer_filter as f
from semiedge.research import peer_meta_evaluation as m


@pytest.fixture(autouse=True)
def isolated_model_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # These tests isolate assembly/sample gates; environment failure has its own explicit case.
    monkeypatch.setattr(f, "_environment", lambda: (None, {"synthetic": "only"}))


def context(n: int = 30, expense: float = 0.0) -> m.ComparisonContext:
    sessions = TradingCalendar("XNYS").sessions_in_range(date(2024, 1, 2), date(2024, 6, 1))[:n]
    return m.ComparisonContext(
        selection_sha256="f" * 64,
        decision_population_sha256="e" * 64,
        source_manifest_sha256="a" * 64,
        specification_sha256="b" * 64,
        risk_profile_sha256="c" * 64,
        costs_sha256="d" * 64,
        transaction_cost_bps=10,
        initial_equity=5000.0,
        sessions=tuple(sessions),
        daily_data_expense=(expense,) * n,
    )


def curves(n: int = 30, expense: float = 0.0) -> dict[str, m.AccountCurve]:
    ctx = context(n, expense)
    result = {}
    for arm in m.ARMS:
        result[arm] = m.AccountCurve(
            context=ctx,
            equity=(5000.0, *(5000.0 - expense * (i + 1) for i in range(n))),
            gross_exposure=(0.2,) * n,
            transaction_costs=(0.0,) * n,
            data_expense=ctx.daily_data_expense,
        )
    result["cash"] = m.AccountCurve(
        context=ctx,
        equity=(5000.0,) * (n + 1),
        gross_exposure=(0.0,) * n,
        transaction_costs=(0.0,) * n,
        data_expense=(0.0,) * n,
    )
    return result


def test_no_current_quarter_label_enters_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    history = training(2)
    target = decision(0, 1.0, evaluation=True)
    current = f.Labelled(
        target, target.decision_at + timedelta(days=7), target.decision_at + timedelta(days=8), True
    )
    received = []

    def fit(labels: object, test: object, start: object) -> dict[str, object]:
        received.extend(labels)
        return {
            "reason": "insufficient_training_evidence",
            "predictions": [
                {
                    "event_id": target.event_id,
                    "probability": None,
                    "accept": False,
                    "abstained": True,
                },
            ],
        }

    monkeypatch.setattr(m.filter_model, "fit_predict", fit)
    result = m.walk_forward(
        [r.decision for r in history] + [target], [*history, current], START, START.replace(month=4)
    )
    assert received == history
    assert result["selected_ids"]["unfiltered"] == [target.event_id]
    assert result["selected_ids"]["logistic"] == []
    assert result["decisions"][0]["abstained"]


def test_common_rules_and_sector_populations_survive_model_abstention() -> None:
    target = decision(0, 1.0, evaluation=True)
    target = replace(target, values=(1.0, 0.1, 0.2, 0.0, 0.0, 0.0, 0.0, 0.0))
    result = m.walk_forward([target], [], START, START.replace(month=4))
    selected = result["selected_ids"]
    assert selected["unfiltered"] == selected["rules"] == selected["sector"] == [target.event_id]
    assert selected["logistic"] == []
    assert result["folds"][0]["reason"] == "insufficient_training_evidence"


def test_long_information_interval_is_purged_even_before_embargo() -> None:
    old = training(1)[0]
    evaluation = decision(0, 1.0, evaluation=True)
    evaluation = replace(evaluation, information_start=old.decision.information_start)
    result = f.fit_predict([old], [evaluation], START)
    assert result["training_rows"] == 0
    assert result["excluded_training_rows"] == 1


def test_label_feature_mismatch_or_duplicate_ids_refused() -> None:
    labelled = training(1)[0]
    altered = replace(labelled.decision, values=(2.0,) * 8)
    with pytest.raises(ValueError, match="mismatch"):
        m.walk_forward([altered], [labelled], START, START.replace(month=4))
    with pytest.raises(ValueError, match="duplicate"):
        m.walk_forward([altered, altered], [], START, START.replace(month=4))


def test_account_return_drawdown_and_no_double_expense() -> None:
    arms = curves(expense=1.0)
    report = m.compare_accounts(arms)
    summary = report["arms"]["logistic"]
    assert summary["net_return"] == pytest.approx(-30 / 5000)
    assert summary["max_drawdown"] == pytest.approx(-30 / 5000)
    assert summary["data_expense_total"] == 30
    assert report["logistic_minus"]["rules"]["paired_lower_95"] == 0
    assert report["verdict"] == "DESCRIPTIVE ONLY"


def test_short_series_has_no_fake_confidence_bound() -> None:
    result = m.compare_accounts(curves(3))
    assert result["logistic_minus"]["rules"]["paired_lower_95"] is None


@pytest.mark.parametrize("fault", ["arm", "cost", "risk", "expense", "cash"])
def test_mismatched_account_comparators_fail_closed(fault: str) -> None:
    arms = curves()
    if fault == "arm":
        del arms["smh"]
    elif fault in ("cost", "risk"):
        raw = arms["smh"].model_dump()
        raw["context"]["transaction_cost_bps" if fault == "cost" else "risk_profile_sha256"] = (
            20 if fault == "cost" else "0" * 64
        )
        arms["smh"] = m.AccountCurve.model_validate(raw)
    elif fault == "expense":
        arms["smh"] = m.AccountCurve.model_validate(
            {**arms["smh"].model_dump(), "data_expense": (1.0,) * 30}
        )
    else:
        arms["cash"] = m.AccountCurve.model_validate(
            {**arms["cash"].model_dump(), "equity": (5000.0,) + (5001.0,) * 30}
        )
    with pytest.raises(ValueError, match=r"arms|context|schedule|cash"):
        m.compare_accounts(arms)


@pytest.mark.parametrize("values", [(-1.0,), (float("nan"),), (0.0, 1.0)])
def test_invalid_account_marks_cannot_produce_metrics(values: tuple[float, ...]) -> None:
    arm = curves(3)["rules"].model_dump()
    arm["equity"] = (5000.0,) + values + (1.0,) * (3 - len(values))
    with pytest.raises(ValidationError):
        m.AccountCurve.model_validate(arm)


def test_missing_calendar_session_is_not_silently_dropped() -> None:
    raw = context().model_dump()
    raw["sessions"] = raw["sessions"][:2] + raw["sessions"][3:]
    raw["daily_data_expense"] = (0.0,) * 29
    with pytest.raises(ValidationError, match="calendar"):
        m.ComparisonContext.model_validate(raw)


def test_account_binding_rejects_wrong_population_or_selected_ids() -> None:
    target = decision(0, 1.0, evaluation=True)
    selection = m.walk_forward([target], [], START, START.replace(month=4))
    sessions = tuple(TradingCalendar("XNYS").sessions_in_range(START.date(), date(2026, 3, 31)))
    accounts = curves(len(sessions))
    for arm, curve in accounts.items():
        raw = curve.model_dump()
        raw["context"]["sessions"] = sessions
        accounts[arm] = m.AccountCurve.model_validate(raw)
    with pytest.raises(ValueError, match=r"population|selection"):
        m.assemble_report(selection, accounts)
    for arm, curve in accounts.items():
        raw = curve.model_dump()
        raw["context"]["decision_population_sha256"] = selection["decision_population_sha256"]
        raw["context"]["selection_sha256"] = selection["selection_sha256"]
        accounts[arm] = m.AccountCurve.model_validate(raw)
    with pytest.raises(ValueError, match="selected IDs"):
        m.assemble_report(selection, accounts)
    raw = accounts["unfiltered"].model_dump()
    raw["selected_event_ids"] = (target.event_id,)
    accounts["unfiltered"] = m.AccountCurve.model_validate(raw)
    for arm in ("rules", "sector", "logistic"):
        raw = accounts[arm].model_dump()
        raw["gross_exposure"] = (0.0,) * len(sessions)
        accounts[arm] = m.AccountCurve.model_validate(raw)
    report = m.assemble_report(selection, accounts)
    assert report["accounts"]["verdict"] == "DESCRIPTIVE ONLY"
    assert selection["model_fit_status"] == "NO_FITTED_FOLDS"
    assert selection["fitted_folds"] == 0
    for field in ("gross_exposure", "transaction_costs", "equity"):
        bad = dict(accounts)
        raw = bad["logistic"].model_dump()
        values = list(raw[field])
        values[-1] += 1.0
        raw[field] = tuple(values)
        bad["logistic"] = m.AccountCurve.model_validate(raw)
        with pytest.raises(ValueError, match="empty model selection"):
            m.assemble_report(selection, bad)


def test_truncated_account_period_cannot_hide_later_drawdown() -> None:
    target = decision(0, 1.0, evaluation=True)
    selection = m.walk_forward([target], [], START, START.replace(month=4))
    accounts = curves(3)
    for arm, curve in accounts.items():
        raw = curve.model_dump()
        raw["context"]["decision_population_sha256"] = selection["decision_population_sha256"]
        raw["context"]["selection_sha256"] = selection["selection_sha256"]
        accounts[arm] = m.AccountCurve.model_validate(raw)
    with pytest.raises(ValueError, match="period"):
        m.assemble_report(selection, accounts)


@pytest.mark.parametrize("field", ["gross_exposure", "transaction_costs", "data_expense"])
@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_nonfinite_cost_or_exposure_is_rejected_by_strict_evidence(field: str, bad: float) -> None:
    raw = curves(3)["rules"].model_dump()
    raw[field] = (bad, 0.0, 0.0)
    with pytest.raises(ValidationError):
        m.AccountCurve.model_validate(raw)


def test_broken_dependency_abstention_is_not_reportable(monkeypatch: pytest.MonkeyPatch) -> None:
    target = decision(0, 1.0, evaluation=True)
    monkeypatch.setattr(
        m.filter_model,
        "fit_predict",
        lambda *_: {
            "reason": "research_dependency_unavailable",
            "predictions": [
                {
                    "event_id": target.event_id,
                    "accept": False,
                    "probability": None,
                    "abstained": True,
                },
            ],
        },
    )
    selection = m.walk_forward([target], [], START, START.replace(month=4))
    assert not selection["reportable"]
    with pytest.raises(ValueError, match="environment failure"):
        m.assemble_report(selection, curves(3))


def test_equivalent_timezone_representations_have_identical_population_digest() -> None:
    from datetime import UTC
    from zoneinfo import ZoneInfo

    target = decision(0, 1.0, evaluation=True)
    ny = ZoneInfo("America/New_York")
    other = replace(
        target,
        decision_at=target.decision_at.astimezone(ny),
        information_start=target.information_start.astimezone(ny),
        features_available_at=target.features_available_at.astimezone(ny),
    )
    a = m.walk_forward([target], [], START, START.replace(month=4))
    b = m.walk_forward([other], [], START.astimezone(UTC), START.replace(month=4).astimezone(UTC))
    assert a["decision_population_sha256"] == b["decision_population_sha256"]
    assert a["selection_sha256"] == b["selection_sha256"]


def test_unknown_failure_reason_is_never_reportable(monkeypatch: pytest.MonkeyPatch) -> None:
    target = decision(0, 1.0, evaluation=True)
    monkeypatch.setattr(
        f,
        "fit_predict",
        lambda *_: {
            "reason": "unknown_future_failure",
            "predictions": [
                {
                    "event_id": target.event_id,
                    "accept": False,
                    "abstained": True,
                    "probability": None,
                },
            ],
        },
    )
    selected = m.walk_forward([target], [], START, START.replace(month=4))
    assert not selected["reportable"]


@pytest.mark.parametrize("field", ["reportable", "selected_ids", "decision_population_sha256"])
def test_tampered_selection_is_rejected(field: str) -> None:
    target = decision(0, 1.0, evaluation=True)
    selected = copy.deepcopy(m.walk_forward([target], [], START, START.replace(month=4)))
    if field == "reportable":
        selected[field] = False
    elif field == "selected_ids":
        selected[field]["rules"] = ["invented"]
    else:
        selected[field] = "0" * 64
    with pytest.raises(ValueError, match="checksum"):
        m.assemble_report(selected, curves(3))


def test_training_evidence_changes_binding_but_not_current_label() -> None:
    row = training(1)[0]
    target = decision(0, 1.0, evaluation=True)
    decisions = [row.decision, target]
    a = m.walk_forward(decisions, [row], START, START.replace(month=4))
    b = m.walk_forward(
        decisions, [replace(row, profitable=not row.profitable)], START, START.replace(month=4)
    )
    assert a["decision_population_sha256"] == b["decision_population_sha256"]
    assert a["selection_sha256"] != b["selection_sha256"]
    current = f.Labelled(
        target, target.decision_at + timedelta(days=7), target.decision_at + timedelta(days=8), True
    )
    c = m.walk_forward(decisions, [row, current], START, START.replace(month=4))
    assert a["selection_sha256"] == c["selection_sha256"]


def test_inconsistent_prediction_threshold_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    target = decision(0, 1.0, evaluation=True)
    monkeypatch.setattr(
        f,
        "fit_predict",
        lambda *_: {
            "reason": None,
            "predictions": [
                {
                    "event_id": target.event_id,
                    "accept": True,
                    "abstained": False,
                    "probability": 0.3,
                },
            ],
        },
    )
    with pytest.raises(ValueError, match="threshold"):
        m.walk_forward([target], [], START, START.replace(month=4))
