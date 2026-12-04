"""Shared populations, chronology and account comparisons on synthetic evidence only."""

from __future__ import annotations

import copy
import importlib.util
from dataclasses import replace
from datetime import UTC, date, timedelta

import pytest
from pydantic import ValidationError
from test_peer_filter import START, decision, training

from semiedge.data.calendar import TradingCalendar
from semiedge.research import peer_filter as f
from semiedge.research import peer_meta_evaluation as m

REAL_ENVIRONMENT = f._environment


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
    original = f.fit_predict

    def fit(labels: object, test: object, start: object) -> dict[str, object]:
        received.extend(labels)
        return original(labels, test, start)

    monkeypatch.setattr(m.filter_model, "fit_predict", fit)
    result = m.walk_forward(
        [r.decision for r in history] + [target],
        [*history, current],
        START,
        START.replace(month=4),
        source_population_sha256="a" * 64,
    )
    assert received == history
    assert result["selected_ids"]["unfiltered"] == [target.event_id]
    assert result["selected_ids"]["logistic"] == []
    assert result["decisions"][0]["abstained"]


def test_common_rules_and_sector_populations_survive_model_abstention() -> None:
    target = decision(0, 1.0, evaluation=True)
    target = replace(target, values=(1.0, 0.1, 0.2, 0.0, 0.0, 0.0, 0.0, 0.0))
    result = m.walk_forward(
        [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
    )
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
        m.walk_forward(
            [altered], [labelled], START, START.replace(month=4), source_population_sha256="a" * 64
        )
    with pytest.raises(ValueError, match="duplicate"):
        m.walk_forward(
            [altered, altered], [], START, START.replace(month=4), source_population_sha256="a" * 64
        )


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
    selection = m.walk_forward(
        [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
    )
    sessions = tuple(TradingCalendar("XNYS").sessions_in_range(START.date(), date(2026, 3, 31)))
    accounts = curves(len(sessions))
    for arm, curve in accounts.items():
        raw = curve.model_dump()
        raw["context"]["sessions"] = sessions
        accounts[arm] = m.AccountCurve.model_validate(raw)
    with pytest.raises(ValueError, match=r"population|selection"):
        m.assemble_report(
            selection,
            accounts,
            decisions=[decision(0, 1.0, evaluation=True)],
            labels=[],
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )
    for arm, curve in accounts.items():
        raw = curve.model_dump()
        raw["context"]["decision_population_sha256"] = selection["decision_population_sha256"]
        raw["context"]["selection_sha256"] = selection["selection_sha256"]
        accounts[arm] = m.AccountCurve.model_validate(raw)
    with pytest.raises(ValueError, match="selected IDs"):
        m.assemble_report(
            selection,
            accounts,
            decisions=[decision(0, 1.0, evaluation=True)],
            labels=[],
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )
    raw = accounts["unfiltered"].model_dump()
    raw["selected_event_ids"] = (target.event_id,)
    accounts["unfiltered"] = m.AccountCurve.model_validate(raw)
    for arm in ("rules", "sector", "logistic"):
        raw = accounts[arm].model_dump()
        raw["gross_exposure"] = (0.0,) * len(sessions)
        accounts[arm] = m.AccountCurve.model_validate(raw)
    report = m.assemble_report(
        selection,
        accounts,
        decisions=[decision(0, 1.0, evaluation=True)],
        labels=[],
        source_population_sha256="a" * 64,
        feature_exclusions=[],
    )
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
            m.assemble_report(
                selection,
                bad,
                decisions=[decision(0, 1.0, evaluation=True)],
                labels=[],
                source_population_sha256="a" * 64,
                feature_exclusions=[],
            )


def test_truncated_account_period_cannot_hide_later_drawdown() -> None:
    target = decision(0, 1.0, evaluation=True)
    selection = m.walk_forward(
        [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
    )
    accounts = curves(3)
    for arm, curve in accounts.items():
        raw = curve.model_dump()
        raw["context"]["decision_population_sha256"] = selection["decision_population_sha256"]
        raw["context"]["selection_sha256"] = selection["selection_sha256"]
        accounts[arm] = m.AccountCurve.model_validate(raw)
    with pytest.raises(ValueError, match="period"):
        m.assemble_report(
            selection,
            accounts,
            decisions=[decision(0, 1.0, evaluation=True)],
            labels=[],
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )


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
        "_environment",
        lambda: ("research_dependency_unavailable", {}),
    )
    selection = m.walk_forward(
        [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
    )
    assert not selection["reportable"]
    with pytest.raises(ValueError, match="environment failure"):
        m.assemble_report(
            selection,
            curves(3),
            decisions=[decision(0, 1.0, evaluation=True)],
            labels=[],
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )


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
    a = m.walk_forward(
        [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
    )
    b = m.walk_forward(
        [other],
        [],
        START.astimezone(UTC),
        START.replace(month=4).astimezone(UTC),
        source_population_sha256="a" * 64,
    )
    assert a["decision_population_sha256"] == b["decision_population_sha256"]
    assert a["selection_sha256"] == b["selection_sha256"]


def test_unknown_failure_reason_is_never_reportable(monkeypatch: pytest.MonkeyPatch) -> None:
    target = decision(0, 1.0, evaluation=True)
    original = f.fit_predict

    def unknown(*args):
        result = original(*args)
        result["reason"] = "unknown_future_failure"
        return result

    monkeypatch.setattr(f, "fit_predict", unknown)
    with pytest.raises(ValueError, match="unknown or inconsistent fold failure"):
        m.walk_forward(
            [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
        )


@pytest.mark.parametrize("field", ["reportable", "selected_ids", "decision_population_sha256"])
def test_tampered_selection_is_rejected(field: str) -> None:
    target = decision(0, 1.0, evaluation=True)
    selected = copy.deepcopy(
        m.walk_forward(
            [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
        )
    )
    if field == "reportable":
        selected[field] = False
    elif field == "selected_ids":
        selected[field]["rules"] = ["invented"]
    else:
        selected[field] = "0" * 64
    with pytest.raises(ValueError, match="checksum"):
        m.assemble_report(
            selected,
            curves(3),
            decisions=[decision(0, 1.0, evaluation=True)],
            labels=[],
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )


def test_training_evidence_changes_binding_but_not_current_label() -> None:
    row = training(1)[0]
    target = decision(0, 1.0, evaluation=True)
    decisions = [row.decision, target]
    a = m.walk_forward(
        decisions, [row], START, START.replace(month=4), source_population_sha256="a" * 64
    )
    b = m.walk_forward(
        decisions,
        [replace(row, profitable=not row.profitable)],
        START,
        START.replace(month=4),
        source_population_sha256="a" * 64,
    )
    assert a["decision_population_sha256"] == b["decision_population_sha256"]
    assert a["selection_sha256"] != b["selection_sha256"]
    current = f.Labelled(
        target, target.decision_at + timedelta(days=7), target.decision_at + timedelta(days=8), True
    )
    c = m.walk_forward(
        decisions, [row, current], START, START.replace(month=4), source_population_sha256="a" * 64
    )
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
        m.walk_forward(
            [target], [], START, START.replace(month=4), source_population_sha256="a" * 64
        )


def selection_for(labels=(), *, exclusions=()):
    target = decision(0, 1.0, evaluation=True)
    return m.walk_forward(
        [row.decision for row in labels] + [target],
        labels,
        START,
        START.replace(month=4),
        exclusions,
        source_population_sha256="a" * 64,
    )


def rehash(selection):
    selection["selection_sha256"] = m._digest(
        {k: v for k, v in selection.items() if k != "selection_sha256"}
    )


@pytest.mark.parametrize(
    "field",
    [
        "training_rows",
        "training_ids",
        "excluded_training_rows",
        "excluded_training_by_reason",
        "fit_cutoff",
        "train_start",
    ],
)
def test_fitter_training_audit_must_match_source_labels(monkeypatch, field):
    original = f.fit_predict

    def corrupt(*args):
        result = original(*args)
        if field.endswith("rows"):
            result[field] += 1
        elif field == "training_ids":
            result[field] = ["invented"]
        elif field == "excluded_training_by_reason":
            result[field] = {"overlap": 999}
        else:
            result[field] = "2020-01-01T00:00:00+00:00"
        return result

    monkeypatch.setattr(f, "fit_predict", corrupt)
    with pytest.raises(ValueError, match="training audit"):
        selection_for(training(4))


@pytest.mark.parametrize(
    "field",
    [
        "training_rows",
        "training_ids",
        "model_fit_status",
        "fitted_folds",
        "fit_cutoff",
        "fold_end",
        "prediction",
        "runtime",
    ],
)
def test_rehashed_inconsistent_fold_cannot_reach_account_report(field):
    selection = selection_for(training(4))
    fold = selection["folds"][0]
    if field == "training_rows":
        fold[field] += 1
    elif field == "training_ids":
        fold[field].append(fold[field][0])
    elif field == "model_fit_status":
        selection[field] = "FITTED"
    elif field == "fitted_folds":
        selection[field] = 1
    elif field == "fit_cutoff":
        fold[field] = "2020-01-01T00:00:00+00:00"
    elif field == "fold_end":
        fold["end"] = selection["start"]
    elif field == "prediction":
        fold["predictions"][0]["accept"] = True
    else:
        fold["runtime_versions"] = {"synthetic": "altered"}
    rehash(selection)
    with pytest.raises(ValueError, match=r"audit|fold|runtime|fit status"):
        m.assemble_report(
            selection,
            curves(3),
            decisions=[decision(0, 1.0, evaluation=True)],
            labels=[],
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )


def test_common_exclusions_are_order_invariant_and_source_bound():
    from datetime import timedelta

    target = decision(0, 1.0, evaluation=True)
    a = f.FeatureExclusion("excluded-a", target.decision_at, "evidence_ineligible")
    b = f.FeatureExclusion(
        "excluded-b", target.decision_at + timedelta(days=1), "missing_or_invalid_feature"
    )
    first, second = selection_for(exclusions=(a, b)), selection_for(exclusions=(b, a))
    assert first == second
    assert first["source_population_sha256"] == "a" * 64
    first["common_feature_exclusions"].reverse()
    rehash(first)
    with pytest.raises(ValueError, match="canonical"):
        m._validate_selection(first)


@pytest.mark.skipif(importlib.util.find_spec("sklearn") is None, reason="optional research fitter")
def test_actual_synthetic_fit_reaches_matched_account_report(monkeypatch):
    monkeypatch.setattr(f, "_environment", REAL_ENVIRONMENT)
    selection = selection_for(training())
    assert selection["model_fit_status"] == "FITTED"
    assert selection["fitted_folds"] == 1
    assert selection["folds"][0]["training_rows"] >= 1000
    assert selection["selected_ids"]["logistic"] == ["eval0"]
    sessions = tuple(TradingCalendar("XNYS").sessions_in_range(START.date(), date(2026, 3, 31)))
    accounts = curves(len(sessions))
    for arm, curve in accounts.items():
        raw = curve.model_dump()
        raw["context"].update(
            sessions=sessions,
            selection_sha256=selection["selection_sha256"],
            decision_population_sha256=selection["decision_population_sha256"],
        )
        raw["selected_event_ids"] = tuple(selection["selected_ids"].get(arm, ()))
        if not raw["selected_event_ids"]:
            raw["gross_exposure"] = (0.0,) * len(sessions)
        accounts[arm] = m.AccountCurve.model_validate(raw)
    result = m.assemble_report(
        selection,
        accounts,
        decisions=[r.decision for r in training()] + [decision(0, 1.0, evaluation=True)],
        labels=training(),
        source_population_sha256="a" * 64,
        feature_exclusions=[],
    )
    assert result["accounts"]["model_fit_status"] == "FITTED"
    assert result["accounts"]["fitted_folds"] == 1
    assert result["accounts"]["verdict"] == "DESCRIPTIVE ONLY"
    selection["folds"][0]["training_ids"].clear()
    assert result["selection_audit"]["folds"][0]["training_ids"]


@pytest.mark.parametrize("bad", ["", "x" * 64, "a" * 63, None])
def test_missing_or_invalid_source_population_is_refused(bad):
    with pytest.raises(ValueError, match="source population"):
        m.walk_forward([], [], START, START.replace(month=4), source_population_sha256=bad)


def test_consistent_fabricated_fit_is_refused_against_original_labels():
    labels = training(4)
    selection = selection_for(labels)
    fold = selection["folds"][0]
    fold.update(
        reason=None,
        training_ids=[f"invented{i}" for i in range(1000)],
        training_rows=1000,
        training_class_counts={"negative": 500, "positive": 500},
        training_identity_counts={"peer_earnings_v1": 1000},
    )
    fold["predictions"][0].update(probability=0.9, accept=True, abstained=False)
    selection["decisions"][0].update(probability=0.9, abstained=False, abstention_reason=None)
    selection["decisions"][0]["gates"]["logistic"] = True
    selection["selected_ids"]["logistic"] = ["eval0"]
    selection.update(fitted_folds=1, model_fit_status="FITTED")
    rehash(selection)
    m._validate_selection(selection)  # Internally consistent does not establish provenance.
    with pytest.raises(ValueError, match="training audit"):
        m.assemble_report(
            selection,
            curves(3),
            decisions=[r.decision for r in labels] + [decision(0, 1.0, evaluation=True)],
            labels=labels,
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )


@pytest.mark.parametrize(
    "field", ["training_class_counts", "training_identity_counts", "training_evidence_sha256"]
)
def test_training_evidence_is_rebuilt_at_final_boundary(field):
    labels = training(4)
    selection = selection_for(labels)
    fold = selection["folds"][0]
    if field == "training_class_counts":
        fold[field] = {"negative": 1, "positive": 3}
    elif field == "training_identity_counts":
        fold[field] = {"peer_earnings_v1": 3}
    else:
        fold[field] = "0" * 64
    rehash(selection)
    with pytest.raises(ValueError, match=r"audit|checksum"):
        m.assemble_report(
            selection,
            curves(3),
            decisions=[r.decision for r in labels] + [decision(0, 1.0, evaluation=True)],
            labels=labels,
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )


def test_inconsistent_environment_flag_is_refused_even_in_blocked_audit(monkeypatch):
    monkeypatch.setattr(f, "_environment", lambda: ("research_dependency_unavailable", {}))
    selection = selection_for()
    selection["folds"][0]["environment_failure"] = False
    rehash(selection)
    with pytest.raises(ValueError, match="failure audit"):
        m._validate_selection(selection)


@pytest.mark.parametrize(
    "fault", ["unfiltered", "rules", "sector", "drop", "clock", "source_hash", "exclusions"]
)
def test_consistent_evaluation_forgery_is_reconciled_against_source(fault):
    source = [decision(0, 1.0, evaluation=True), decision(1, 1.0, evaluation=True)]
    selection = m.walk_forward(
        source, [], START, START.replace(month=4), source_population_sha256="a" * 64
    )
    if fault in ("unfiltered", "rules", "sector"):
        row = selection["decisions"][0]
        row["gates"][fault] = not row["gates"][fault]
        selection["selected_ids"][fault] = [
            r["event_id"] for r in selection["decisions"] if r["gates"][fault]
        ]
    elif fault == "drop":
        selection["decisions"].pop()
        selection["folds"][0]["predictions"].pop()
        for arm, ids in selection["selected_ids"].items():
            selection["selected_ids"][arm] = [i for i in ids if i != "eval1"]
    elif fault == "clock":
        selection["decisions"][0]["decision_at"] = (
            (source[0].decision_at + timedelta(seconds=1)).astimezone(UTC).isoformat()
        )
    elif fault == "source_hash":
        selection["source_population_sha256"] = "b" * 64
    else:
        selection["common_feature_exclusions"] = [
            {
                "event_id": "excluded",
                "decision_at": source[0].decision_at.astimezone(UTC).isoformat(),
                "reason": "evidence_ineligible",
            }
        ]
    rehash(selection)
    m._validate_selection(selection)
    with pytest.raises(ValueError, match=r"source|evaluation"):
        m.assemble_report(
            selection,
            curves(3),
            decisions=source,
            labels=[],
            source_population_sha256="a" * 64,
            feature_exclusions=[],
        )


def test_final_source_validation_is_invariant_to_input_order():
    labels = training(4)
    source = [r.decision for r in labels] + [decision(0, 1.0, evaluation=True)]
    selection = selection_for(labels)
    m.validate_training_evidence(
        selection,
        list(reversed(source)),
        list(reversed(labels)),
        source_population_sha256="a" * 64,
        feature_exclusions=[],
    )
