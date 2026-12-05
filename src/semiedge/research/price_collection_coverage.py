"""As-of training feasibility only; no model fit, returns or strategy verdict."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from semiedge.data.calendar import TradingCalendar
from semiedge.research.price_collection import MEMBERS, digest
from semiedge.research.price_collection_labels import NativeOutcome

NY = ZoneInfo("America/New_York")
EVALUATION_START = datetime(2019, 1, 1, tzinfo=NY)
EVALUATION_END = datetime(2026, 11, 14, tzinfo=NY)


def _aware(value: Any) -> datetime:
    stamp = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("aware coverage clock required")
    return stamp


def _fold(tape: Sequence[dict[str, Any]], quarter: datetime, end: datetime) -> dict[str, Any]:
    start = quarter.replace(year=quarter.year - 3)
    cal = TradingCalendar("XNYS")
    prior = cal.sessions_in_range(
        quarter.date() - timedelta(days=60), quarter.date() - timedelta(days=1)
    )
    cutoff = cal.session_open(prior[-20])
    counts: dict[str, Counter[str]] = {m: Counter() for m in MEMBERS}
    classes = {m: Counter[str]() for m in MEMBERS}
    training_ids: dict[str, list[str]] = {m: [] for m in MEMBERS}
    test_counts = Counter[str]()
    for row in tape:
        c = row["candidate"]
        member, decision = c["member"], _aware(c["decision_at"])
        if quarter <= decision < end:
            test_counts[member] += 1
        if not start <= decision < quarter:
            continue
        counts[member]["raw_triggers_in_training_window"] += 1
        if decision >= cutoff:
            counts[member]["embargo_decision"] += 1
            continue
        if row["disposition"] != "admitted":
            counts[member][row["disposition"]] += 1
            continue
        base = row["base"]
        # Only information available at the historical cutoff may choose a reason/class.
        if _aware(base["observed_at"]) >= cutoff:
            counts[member]["outcome_unavailable_at_cutoff"] += 1
            continue
        if base["status"] != "completed":
            counts[member]["known_" + base["status"]] += 1
            continue
        if _aware(base["label_available_at"]) >= cutoff:
            counts[member]["label_unavailable_at_cutoff"] += 1
            continue
        counts[member]["usable_training_labels"] += 1
        classes[member]["positive" if base["profitable"] else "negative"] += 1
        training_ids[member].append(c["event_id"])
    included = [m for m in MEMBERS if counts[m]["usable_training_labels"] >= 100]
    pooled = sum(counts[m]["usable_training_labels"] for m in included)
    positive, negative = (
        sum(classes[m][name] for m in included) for name in ("positive", "negative")
    )
    eligible = pooled >= 1000 and min(positive, negative) >= 100
    return {
        "start": quarter.astimezone(UTC).isoformat(),
        "end": end.astimezone(UTC).isoformat(),
        "training_start": start.astimezone(UTC).isoformat(),
        "embargo_cutoff": cutoff.isoformat(),
        "members": {
            m: {
                "counts": dict(counts[m]),
                "classes_available_at_cutoff": dict(classes[m]),
                "included_by_member_count": m in included,
                "training_ids": training_ids[m],
                "evaluation_raw_triggers": test_counts[m],
            }
            for m in MEMBERS
        },
        "included_members": included,
        "excluded_members": [m for m in MEMBERS if m not in included],
        "pooled_training_labels": pooled,
        "positive_available": positive,
        "negative_available": negative,
        "count_gates_met": eligible,
        "model_status": "NOT_FITTED_COUNT_GATES_ONLY"
        if eligible
        else "ABSTAIN_INSUFFICIENT_TRAINING_EVIDENCE",
    }


def coverage(tape: Sequence[dict[str, Any]]) -> dict[str, Any]:
    ids = []
    dispositions: dict[str, Counter[str]] = {m: Counter() for m in MEMBERS}
    native: dict[str, Counter[str]] = {m: Counter() for m in MEMBERS}
    for row in tape:
        c = row["candidate"]
        if c["member"] not in MEMBERS:
            raise ValueError("unknown price collection identity")
        ids.append(c["event_id"])
        dispositions[c["member"]][row["disposition"]] += 1
        if row["base"] is not None:
            outcome = NativeOutcome(**row["base"])
            if outcome.event_id != c["event_id"]:
                raise ValueError("native outcome identity differs from candidate")
            native[c["member"]][outcome.status] += 1
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate source candidate")
    ordered = sorted(
        tape,
        key=lambda row: (_aware(row["candidate"]["decision_at"]), row["candidate"]["event_id"]),
    )
    folds, quarter = [], EVALUATION_START
    while quarter < EVALUATION_END:
        following = (
            quarter.replace(year=quarter.year + 1, month=1)
            if quarter.month == 10
            else quarter.replace(month=quarter.month + 3)
        )
        folds.append(_fold(ordered, quarter, min(following, EVALUATION_END)))
        quarter = following
    return {
        "schema": "price_collection_coverage_v1",
        "model_fit_performed": False,
        "model_ready": False,
        "scope": "exploratory training coverage only; no account returns or strategy PASS",
        "source_population_sha256": digest(ordered),
        "raw_trigger_count": len(tape),
        "dispositions": {m: dict(dispositions[m]) for m in MEMBERS},
        "native_statuses_at_dataset_end": {m: dict(native[m]) for m in MEMBERS},
        "folds": folds,
        "folds_meeting_count_gates": sum(f["count_gates_met"] for f in folds),
        "remaining_gates": [
            "reviewed_native_label_provenance",
            "generic_fitter_and_synthetic_controls",
            "reviewed_common_account_replay",
            "source_rights_and_coverage_truth",
        ],
    }
