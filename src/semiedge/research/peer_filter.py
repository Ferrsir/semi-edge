"""Causal common features and a fixed, abstaining quarterly logistic research filter.

No real-data fit is run here. Executable labels and reviewed input adapters remain required.
"""

from __future__ import annotations

import math
import warnings
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6
from semiedge.research.peer_earnings import Observation, assess

FEATURES = (
    "surprise", "announcer_ear", "sector_ear", "peer_ear", "spy_return20", "spy_vol20",
    "peer_atr14_fraction", "peer_sector_return20",
)  # fmt: skip
STRATEGIES = ("peer_earnings_v1",)
THRESHOLD = 0.55
SKLEARN_VERSION = "1.9.1"


def features(
    observation: Observation, bars: Mapping[str, h6.Bars], sessions: list[date]
) -> tuple[float, ...]:
    """Read only completed bars ending at reaction close; undefined vectors fail closed."""
    assessment = assess(observation)
    if not assessment.eligible:
        raise ValueError("observation not eligible for the common feature population")
    if len(set(sessions)) != len(sessions) or sessions != sorted(sessions):
        raise ValueError("feature calendar must be sorted and unique")
    i = sessions.index(assessment.reaction_session)
    if i < 20:
        raise ValueError("features require 21 complete sessions")
    window = sessions[i - 20 : i + 1]
    if window != TradingCalendar("XNYS").sessions_in_range(window[0], window[-1]):
        raise ValueError("feature history must be contiguous XNYS sessions")
    a, peer = observation.announcement, observation.peer_calendar.symbol
    spans = ((a.symbol, i - 1), (peer, i - 20), ("SPY", i - 20), ("SMH", i - 20))
    for symbol, start in spans:
        if symbol not in bars:
            raise ValueError("missing feature symbol")
        b = bars[symbol]
        if any(getattr(b, k).shape != (len(sessions),) for k in h6.FIELDS):
            raise ValueError("feature bars do not align with calendar")
        values = np.column_stack([getattr(b, k)[start : i + 1] for k in h6.FIELDS])
        if len(values) != i + 1 - start or not np.isfinite(values).all():
            raise ValueError("missing or invalid common feature input")
        o, high, low, close, volume = values.T
        if not (
            (low > 0)
            & (volume >= 0)
            & (high >= np.maximum(o, close))
            & (low <= np.minimum(o, close))
        ).all():
            raise ValueError("invalid common feature bar")
    spy, smh, own = bars["SPY"].close, bars["SMH"].close, bars[peer]
    spy_reaction = math.log(spy[i]) - math.log(spy[i - 1])
    log20 = np.diff(np.log(spy[i - 20 : i + 1]))
    previous = own.close[i - 14 : i]
    high, low = own.high[i - 13 : i + 1], own.low[i - 13 : i + 1]
    true_range = np.maximum.reduce((high - low, abs(high - previous), abs(low - previous)))
    stock = bars[a.symbol].close
    vector = (
        a.reported_eps - a.estimated_eps,
        math.log(stock[i]) - math.log(stock[i - 1]) - spy_reaction,
        math.log(smh[i]) - math.log(smh[i - 1]) - spy_reaction,
        math.log(own.close[i]) - math.log(own.close[i - 1]) - spy_reaction,
        math.log(spy[i]) - math.log(spy[i - 20]),
        float(log20.std(ddof=1)),
        float(true_range.mean() / own.close[i]),
        math.log(own.close[i])
        - math.log(own.close[i - 20])
        - math.log(smh[i])
        + math.log(smh[i - 20]),
    )
    if not all(math.isfinite(v) for v in vector):
        raise ValueError("nonfinite common feature")
    return vector


def _aware(times: Sequence[datetime]) -> None:
    if any(t.tzinfo is None or t.utcoffset() is None for t in times):
        raise ValueError("research clocks must be timezone-aware")


@dataclass(frozen=True)
class Decision:
    event_id: str
    strategy: str
    decision_at: datetime
    information_start: datetime
    features_available_at: datetime
    values: tuple[float, ...]

    def __post_init__(self) -> None:
        _aware((self.decision_at, self.information_start, self.features_available_at))
        if not self.event_id or self.strategy not in STRATEGIES:
            raise ValueError("unknown identity or empty event ID")
        if max(self.information_start, self.features_available_at) > self.decision_at:
            raise ValueError("features or information start after decision")
        if (
            type(self.values) is not tuple
            or len(self.values) != len(FEATURES)
            or any(type(x) is not float for x in self.values)
            or not all(math.isfinite(x) for x in self.values)
        ):
            raise ValueError("complete finite common feature vector required")


@dataclass(frozen=True)
class Labelled:
    decision: Decision
    outcome_end: datetime
    label_available_at: datetime
    profitable: bool

    def __post_init__(self) -> None:
        _aware((self.outcome_end, self.label_available_at))
        if not self.decision.decision_at < self.outcome_end <= self.label_available_at:
            raise ValueError("invalid label information clock")
        if type(self.profitable) is not bool:
            raise ValueError("training label must be an observed Boolean")


@dataclass(frozen=True)
class FeatureExclusion:
    event_id: str
    decision_at: datetime
    reason: str

    def __post_init__(self) -> None:
        _aware((self.decision_at,))
        if not self.event_id or self.reason not in (
            "evidence_ineligible",
            "missing_or_invalid_feature",
        ):
            raise ValueError("explicit common feature-exclusion identity/reason required")


def feature_population(
    observations: Sequence[Observation],
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
) -> dict[str, Any]:
    """Count feature failures once for a caller's already-deduplicated common input population."""
    vectors = {}
    excluded = []
    seen = set()
    for observation in observations:
        assessment = assess(observation)
        if assessment.event_id in seen:
            raise ValueError("duplicate feature-population identity")
        seen.add(assessment.event_id)
        if not assessment.eligible:
            excluded.append(
                FeatureExclusion(
                    assessment.event_id, observation.decision_at, "evidence_ineligible"
                )
            )
            continue
        try:
            vectors[assessment.event_id] = features(observation, bars, sessions)
        except ValueError:
            excluded.append(
                FeatureExclusion(
                    assessment.event_id, observation.decision_at, "missing_or_invalid_feature"
                )
            )
    return {
        "vectors": vectors,
        "exclusions": tuple(excluded),
        "counts": dict(Counter(r.reason for r in excluded)),
    }


def _matrix(rows: Sequence[Decision]) -> pd.DataFrame:
    return pd.DataFrame(
        [{**dict(zip(FEATURES, r.values, strict=True)), "strategy": r.strategy} for r in rows],
        columns=[*FEATURES, "strategy"],
    )


def _boundaries(start: datetime) -> tuple[datetime, datetime, datetime]:
    _aware((start,))
    local = start.astimezone(ZoneInfo("America/New_York"))
    if local.month not in (1, 4, 7, 10) or local.day != 1 or local.time().isoformat() != "00:00:00":
        raise ValueError("evaluation starts at New York calendar-quarter midnight")
    train_start = local.replace(year=local.year - 3)
    end = (
        local.replace(year=local.year + 1, month=1)
        if local.month == 10
        else local.replace(month=local.month + 3)
    )
    cal = TradingCalendar("XNYS")
    prior = cal.sessions_in_range(
        local.date() - timedelta(days=60), local.date() - timedelta(days=1)
    )
    embargo_start = cal.session_open(prior[-20])
    return train_start, embargo_start, end


def fit_predict(
    labels: Sequence[Labelled],
    candidates: Sequence[Decision],
    evaluation_start: datetime,
) -> dict[str, Any]:
    """Fit only eligible trailing labels. Insufficient data/dependency/convergence abstains."""
    train_start, cutoff, end = _boundaries(evaluation_start)
    environment_reason, versions = _environment()
    if any(not evaluation_start <= r.decision_at < end for r in candidates):
        raise ValueError("candidate outside its evaluation quarter")
    ids = [r.decision.event_id for r in labels] + [r.event_id for r in candidates]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate event identity across training/evaluation")
    reasons: Counter[str] = Counter()
    train = []
    for row in labels:
        reason = _training_exclusion(row, train_start, cutoff, evaluation_start, candidates)
        if reason is None:
            train.append(row)
        else:
            reasons[reason] += 1
    train.sort(key=lambda r: (r.decision.decision_at, r.decision.event_id))
    classes = Counter(r.profitable for r in train)
    strategies = Counter(r.decision.strategy for r in train)
    result: dict[str, Any] = {
        "fit_cutoff": cutoff.astimezone(UTC).isoformat(),
        "train_start": train_start.astimezone(UTC).isoformat(),
        "training_rows": len(train),
        "excluded_training_rows": len(labels) - len(train),
        "excluded_training_by_reason": dict(reasons),
        "training_ids": [r.decision.event_id for r in train],
        "reason": None,
        "runtime_versions": versions,
        "environment_failure": environment_reason is not None,
        "predictions": [],
    }
    enough = len(train) >= 1000 and min(classes.get(False, 0), classes.get(True, 0)) >= 100
    enough = enough and all(
        strategies.get(s, 0) >= 100 for s in ({r.strategy for r in candidates} | set(strategies))
    )
    if environment_reason is not None:
        result["reason"] = environment_reason
    elif not enough:
        result["reason"] = "insufficient_training_evidence"
    else:
        result["reason"], probabilities = _fit(train, candidates)
        result["environment_failure"] = result["reason"] in (
            "research_dependency_unavailable",
            "research_dependency_version_mismatch",
            "nonfinite_model_output",
        )
        if result["reason"] is None:
            result["predictions"] = [
                {
                    "event_id": r.event_id,
                    "probability": p,
                    "accept": p >= THRESHOLD,
                    "abstained": False,
                }
                for r, p in zip(candidates, probabilities, strict=True)
            ]
            return result
    result["predictions"] = [
        {"event_id": r.event_id, "probability": None, "accept": False, "abstained": True}
        for r in candidates
    ]
    return result


def _environment() -> tuple[str | None, dict[str, str]]:
    versions = {"numpy": np.__version__, "pandas": pd.__version__}
    try:
        import scipy  # type: ignore[import-untyped]  # noqa: PLC0415
        import sklearn  # noqa: PLC0415
    except ImportError:
        return "research_dependency_unavailable", versions
    versions.update(scipy=scipy.__version__, sklearn=sklearn.__version__)
    return (
        None if sklearn.__version__ == SKLEARN_VERSION else "research_dependency_version_mismatch"
    ), versions


def _training_exclusion(
    row: Labelled,
    start: datetime,
    cutoff: datetime,
    evaluation: datetime,
    candidates: Sequence[Decision],
) -> str | None:
    if not start <= row.decision.decision_at < evaluation:
        return "outside_training_window"
    if row.decision.decision_at >= cutoff or row.outcome_end >= cutoff:
        return "embargo"
    if row.label_available_at >= cutoff:
        return "late_label"
    if any(
        row.decision.information_start <= other.decision_at
        and other.information_start <= row.outcome_end
        for other in candidates
    ):
        return "overlap"
    return None


def _fit(
    train: Sequence[Labelled], candidates: Sequence[Decision]
) -> tuple[str | None, list[float]]:
    try:
        import sklearn  # noqa: PLC0415
        from sklearn.compose import ColumnTransformer  # noqa: PLC0415
        from sklearn.exceptions import ConvergenceWarning  # noqa: PLC0415
        from sklearn.linear_model import LogisticRegression  # noqa: PLC0415
        from sklearn.pipeline import make_pipeline  # noqa: PLC0415
        from sklearn.preprocessing import OneHotEncoder, StandardScaler  # noqa: PLC0415
    except ImportError:
        return "research_dependency_unavailable", []
    if sklearn.__version__ != SKLEARN_VERSION:
        return "research_dependency_version_mismatch", []
    prepare = ColumnTransformer(
        [
            ("continuous", StandardScaler(), list(FEATURES)),
            (
                "identity",
                OneHotEncoder(categories=[list(STRATEGIES)], sparse_output=False),
                ["strategy"],
            ),
        ]
    )
    model = make_pipeline(
        prepare,
        LogisticRegression(
            C=1.0,
            l1_ratio=0.0,
            class_weight=None,
            solver="lbfgs",
            tol=1e-8,
            max_iter=1000,
            random_state=20261203,
        ),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConvergenceWarning)
        model.fit(_matrix([r.decision for r in train]), [int(r.profitable) for r in train])
    if any(issubclass(w.category, ConvergenceWarning) for w in caught):
        return "fit_not_converged", []
    if not candidates:
        return None, []
    probabilities = model.predict_proba(_matrix(candidates))[:, 1]
    if not np.isfinite(probabilities).all():
        return "nonfinite_model_output", []
    return None, [float(p) for p in probabilities]
