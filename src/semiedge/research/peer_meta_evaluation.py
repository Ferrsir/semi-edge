"""Quarterly meta-filter assembly and matched-account reporting; no replay or market I/O."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, Self
from zoneinfo import ZoneInfo

import numpy as np
from pydantic import Field, model_validator

from semiedge.data.calendar import TradingCalendar
from semiedge.research import peer_filter as filter_model
from semiedge.research.peer_earnings import EvidenceModel

ARMS = frozenset(("cash", "smh", "etf_replay", "unfiltered", "rules", "sector", "logistic"))


def walk_forward(
    decisions: Sequence[filter_model.Decision],
    labels: Sequence[filter_model.Labelled],
    start: datetime,
    end: datetime,
    feature_exclusions: Sequence[filter_model.FeatureExclusion] = (),
) -> dict[str, Any]:
    """Retain every evaluation decision; pass only earlier-quarter labels into each fit."""
    filter_model._boundaries(start)
    _evaluation_end(end)
    if start >= end:
        raise ValueError("evaluation interval must contain complete calendar quarters")
    ids = {row.event_id: row for row in decisions}
    if len(ids) != len(decisions):
        raise ValueError("duplicate decision identity")
    labelled = {row.decision.event_id: row for row in labels}
    if len(labelled) != len(labels):
        raise ValueError("duplicate label identity")
    if any(ids.get(key) != row.decision for key, row in labelled.items()):
        raise ValueError("label and decision feature/clock evidence mismatch")
    ordered = sorted(decisions, key=lambda r: (r.decision_at, r.event_id))
    rejected_ids = [r.event_id for r in feature_exclusions]
    if len(set(rejected_ids)) != len(rejected_ids) or set(rejected_ids) & set(ids):
        raise ValueError("common feature-exclusion population overlaps eligible decisions")
    folds, audit = [], []
    quarter = start
    selected: dict[str, list[str]] = {k: [] for k in ("unfiltered", "rules", "sector", "logistic")}
    while quarter < end:
        _, _, next_quarter = filter_model._boundaries(quarter)
        fold_end = min(next_quarter, end)
        test = [row for row in ordered if quarter <= row.decision_at < fold_end]
        history = [row for row in labels if row.decision.decision_at < quarter]
        # No current-quarter outcome/label is passed into this function.
        fit = filter_model.fit_predict(history, test, quarter)
        _validate_predictions(fit, test)
        predictions = {r["event_id"]: r for r in fit["predictions"]}
        used = set(fit.get("training_ids", ()))
        if not used <= {row.decision.event_id for row in history}:
            raise ValueError("fitter reports unknown training identities")
        fit["training_evidence_sha256"] = _digest(
            [
                asdict(row)
                for row in sorted(history, key=lambda r: r.decision.event_id)
                if row.decision.event_id in used
            ]
        )
        folds.append(
            {
                "start": quarter.astimezone(UTC).isoformat(),
                "end": fold_end.astimezone(UTC).isoformat(),
                **fit,
            }
        )
        for row in test:
            prediction = predictions[row.event_id]
            gates = {
                "unfiltered": True,
                "rules": row.values[filter_model.FEATURES.index("surprise")] > 0
                and row.values[filter_model.FEATURES.index("announcer_ear")] > 0,
                "sector": row.values[filter_model.FEATURES.index("sector_ear")] > 0,
                "logistic": prediction["accept"],
            }
            for arm, accept in gates.items():
                if accept:
                    selected[arm].append(row.event_id)
            audit.append(
                {
                    "event_id": row.event_id,
                    "decision_at": row.decision_at.astimezone(UTC).isoformat(),
                    "gates": gates,
                    "probability": prediction["probability"],
                    "abstained": prediction["abstained"],
                    "abstention_reason": fit["reason"],
                }
            )
        quarter = next_quarter
    population = [
        {
            "event_id": r.event_id,
            "strategy": r.strategy,
            "decision_at": r.decision_at.astimezone(UTC).isoformat(),
            "information_start": r.information_start.astimezone(UTC).isoformat(),
            "features_available_at": r.features_available_at.astimezone(UTC).isoformat(),
            "values": r.values,
        }
        for r in ordered
        if start <= r.decision_at < end
    ]
    digest = hashlib.sha256(
        json.dumps(
            population,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()
    result = {
        "start": start.astimezone(UTC).isoformat(),
        "end": end.astimezone(UTC).isoformat(),
        "reportable": _reportable(folds),
        "fitted_folds": sum(fold.get("reason") is None for fold in folds),
        "model_fit_status": "FITTED"
        if any(fold.get("reason") is None for fold in folds)
        else "NO_FITTED_FOLDS",
        "decision_population_sha256": digest,
        "common_feature_exclusions": [
            {
                "event_id": r.event_id,
                "reason": r.reason,
                "decision_at": r.decision_at.astimezone(UTC).isoformat(),
            }
            for r in feature_exclusions
            if start <= r.decision_at < end
        ],
        "selected_ids": selected,
        "folds": folds,
        "decisions": audit,
        "note": "entry selections only; executable account replay still required",
    }
    result["selection_sha256"] = _digest(result)
    return result


class ComparisonContext(EvidenceModel):
    selection_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision_population_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    specification_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    risk_profile_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    costs_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    transaction_cost_bps: Literal[10, 20]
    initial_equity: float = Field(ge=5000.0, le=5000.0)
    sessions: tuple[date, ...]
    daily_data_expense: tuple[float, ...]

    @model_validator(mode="after")
    def complete(self) -> Self:
        if not self.sessions or self.sessions != tuple(
            TradingCalendar("XNYS").sessions_in_range(self.sessions[0], self.sessions[-1])
        ):
            raise ValueError("common account calendar must be complete ordered XNYS sessions")
        if len(self.daily_data_expense) != len(self.sessions) or any(
            x < 0 for x in self.daily_data_expense
        ):
            raise ValueError("complete nonnegative data-expense schedule required")
        return self


class AccountCurve(EvidenceModel):
    context: ComparisonContext
    selected_event_ids: tuple[str, ...] = ()
    # Already net of transaction costs and these data-expense debits. No second subtraction.
    equity: tuple[float, ...]
    gross_exposure: tuple[float, ...]
    transaction_costs: tuple[float, ...]
    data_expense: tuple[float, ...]

    @model_validator(mode="after")
    def accounting_shape(self) -> Self:
        if len(set(self.selected_event_ids)) != len(self.selected_event_ids):
            raise ValueError("duplicate selected event identity in account replay")
        n = len(self.context.sessions)
        if len(self.equity) != n + 1 or self.equity[0] != self.context.initial_equity:
            raise ValueError("account curve needs initial equity plus every session mark")
        if any(
            len(x) != n for x in (self.gross_exposure, self.transaction_costs, self.data_expense)
        ):
            raise ValueError("account cost/exposure schedule does not align with sessions")
        if any(
            x < 0
            for values in (
                self.equity,
                self.gross_exposure,
                self.transaction_costs,
                self.data_expense,
            )
            for x in values
        ):
            raise ValueError("negative equity, costs or gross exposure")
        if any(a == 0 and b != 0 for a, b in zip(self.equity[:-1], self.equity[1:], strict=True)):
            raise ValueError("a zero-equity account cannot resurrect")
        return self


def _daily(curve: AccountCurve) -> np.ndarray:
    equity = np.asarray(curve.equity)
    returns = np.zeros(len(equity) - 1)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        np.divide(equity[1:] - equity[:-1], equity[:-1], out=returns, where=equity[:-1] > 0)
    if not np.isfinite(returns).all():
        raise ValueError("nonfinite derived account return")
    return returns


def _bound(differences: np.ndarray) -> float | None:
    n = len(differences)
    if n < 20:
        return None
    rng = np.random.default_rng(20261203)
    values = np.empty(10_000)
    for j in range(len(values)):
        starts = rng.integers(0, n - 19, math.ceil(n / 20))
        pick = (starts[:, None] + np.arange(20)[None, :]).ravel()[:n]
        values[j] = differences[pick].mean()
    return float(np.percentile(values, 5, method="linear"))


def compare_accounts(curves: Mapping[str, AccountCurve]) -> dict[str, Any]:
    """Compare supplied, already-net replay equity; never construct a replay from event returns."""
    if set(curves) != ARMS:
        raise ValueError("all seven comparator arms are required")
    curves = {
        name: AccountCurve.model_validate_json(curve.model_dump_json())
        for name, curve in curves.items()
    }
    context = curves["rules"].context
    if any(curve.context != context for curve in curves.values()):
        raise ValueError("account arms have mismatched period, risk, data or cost context")
    for name, curve in curves.items():
        expected = (0.0,) * len(context.sessions) if name == "cash" else context.daily_data_expense
        if curve.data_expense != expected:
            raise ValueError("account data-expense schedule mismatch")
    cash = curves["cash"]
    if any(x != context.initial_equity for x in cash.equity) or any(
        x != 0 for values in (cash.gross_exposure, cash.transaction_costs) for x in values
    ):
        raise ValueError("cash baseline must be zero-interest cash without trades")
    summaries = {}
    daily = {}
    for name, curve in curves.items():
        equity = np.asarray(curve.equity)
        daily[name] = _daily(curve)
        summaries[name] = {
            "net_return": float(equity[-1] / equity[0] - 1),
            "max_drawdown": float(np.min(equity / np.maximum.accumulate(equity) - 1)),
            "average_gross_exposure": float(np.mean(curve.gross_exposure)),
            "transaction_cost_total": float(sum(curve.transaction_costs)),
            "data_expense_total": float(sum(curve.data_expense)),
        }
    pairs = {}
    for baseline in sorted(ARMS - {"logistic"}):
        differences = daily["logistic"] - daily[baseline]
        pairs[baseline] = {
            "incremental_net_return": summaries["logistic"]["net_return"]
            - summaries[baseline]["net_return"],
            "mean_paired_session_return": float(differences.mean()),
            "paired_lower_95": _bound(differences),
        }
    return {
        "context": context.model_dump(mode="json"),
        "arms": summaries,
        "logistic_minus": pairs,
        "verdict": "DESCRIPTIVE ONLY",
        "binding": "unbound_account_diagnostics",
        "note": "supplied replay accounting; no new replay, strategy pass or risk certification",
    }


def _digest(value: object) -> str:
    def clock(item: object) -> str:
        if isinstance(item, datetime):
            return item.astimezone(UTC).isoformat()
        raise TypeError("unsupported evidence value")

    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False, default=clock
        ).encode()
    ).hexdigest()


def _reportable(folds: Sequence[Mapping[str, Any]]) -> bool:
    return bool(folds) and all(
        fold.get("reason") in (None, "insufficient_training_evidence", "fit_not_converged")
        and not fold.get("environment_failure", False)
        for fold in folds
    )


def _evaluation_end(end: datetime) -> None:
    filter_model._aware((end,))
    local = end.astimezone(ZoneInfo("America/New_York"))
    if local.time().isoformat() != "00:00:00":
        raise ValueError("evaluation ends at New York midnight")


def _validate_predictions(fit: Mapping[str, Any], test: Sequence[filter_model.Decision]) -> None:
    predictions = fit["predictions"]
    ids = [p["event_id"] for p in predictions]
    if len(ids) != len(set(ids)) or set(ids) != {r.event_id for r in test}:
        raise ValueError("fitter prediction population does not match evaluation")
    for row in predictions:
        p, accept, abstained = row["probability"], row["accept"], row["abstained"]
        if type(accept) is not bool or type(abstained) is not bool:
            raise ValueError("prediction gates must be Boolean")
        if abstained != (fit.get("reason") is not None):
            raise ValueError("prediction abstention contradicts fold status")
        if abstained:
            if accept or p is not None:
                raise ValueError("abstention cannot accept or carry a probability")
        elif (
            type(p) is not float
            or not math.isfinite(p)
            or not 0 <= p <= 1
            or accept != (p >= filter_model.THRESHOLD)
        ):
            raise ValueError("prediction violates fixed threshold/probability contract")


def _validate_selection(selection: Mapping[str, Any]) -> None:
    raw = dict(selection)
    digest = raw.pop("selection_sha256")
    if digest != _digest(raw):
        raise ValueError("selection evidence checksum mismatch")
    if selection["reportable"] != _reportable(selection["folds"]):
        raise ValueError("selection reportability contradicts fold audit")
    expected: dict[str, list[str]] = {k: [] for k in ("unfiltered", "rules", "sector", "logistic")}
    seen = set()
    for row in selection["decisions"]:
        if row["event_id"] in seen or set(row["gates"]) != set(expected):
            raise ValueError("invalid decision audit identity or arms")
        seen.add(row["event_id"])
        for arm, accepted in row["gates"].items():
            if type(accepted) is not bool:
                raise ValueError("non-Boolean decision audit gate")
            if accepted:
                expected[arm].append(row["event_id"])
    if expected != selection["selected_ids"]:
        raise ValueError("selected IDs contradict decision audit gates")


def assemble_report(
    selection: Mapping[str, Any], curves: Mapping[str, AccountCurve]
) -> dict[str, Any]:
    """Bind supplied native replays to the exact shared feature population and entry IDs."""
    _validate_selection(selection)
    if not selection.get("reportable", False):
        raise ValueError("model environment failure cannot produce a reportable comparison")
    if set(curves) != ARMS:
        raise ValueError("all seven comparator arms are required")
    expected_digest = selection["decision_population_sha256"]
    if any(c.context.selection_sha256 != selection["selection_sha256"] for c in curves.values()):
        raise ValueError("replay does not bind the model selection and training evidence")
    if any(c.context.decision_population_sha256 != expected_digest for c in curves.values()):
        raise ValueError("replay does not cover the selected decision population")
    start = datetime.fromisoformat(selection["start"])
    end = datetime.fromisoformat(selection["end"])
    filter_model._boundaries(start)
    _evaluation_end(end)
    expected_sessions = tuple(
        TradingCalendar("XNYS").sessions_in_range(
            start.astimezone(ZoneInfo("America/New_York")).date(),
            end.astimezone(ZoneInfo("America/New_York")).date() - timedelta(days=1),
        )
    )
    if any(curve.context.sessions != expected_sessions for curve in curves.values()):
        raise ValueError("replay period does not match the full evaluation interval")
    if any(curves[arm].selected_event_ids for arm in ("cash", "smh", "etf_replay")):
        raise ValueError("benchmark arms cannot claim selected model event IDs")
    for arm in ("unfiltered", "rules", "sector", "logistic"):
        if set(curves[arm].selected_event_ids) != set(selection["selected_ids"][arm]):
            raise ValueError("replay selected IDs do not match the model arm")
    accounts = compare_accounts(curves)
    accounts["binding"] = "matched_selection_and_period"
    _validate_empty_selections(curves)
    return {"selection_audit": dict(selection), "accounts": accounts}


def _validate_empty_selections(curves: Mapping[str, AccountCurve]) -> None:
    for arm in ("unfiltered", "rules", "sector", "logistic"):
        curve = curves[arm]
        if not curve.selected_event_ids:
            if any(x != 0 for seq in (curve.gross_exposure, curve.transaction_costs) for x in seq):
                raise ValueError("an empty model selection cannot trade or hold gross exposure")
            expected = curve.context.initial_equity
            for equity, debit in zip(curve.equity[1:], curve.data_expense, strict=True):
                expected -= debit
                if not math.isclose(equity, expected, rel_tol=1e-12, abs_tol=1e-8):
                    raise ValueError(
                        "an empty model selection can change equity only by data expense"
                    )
