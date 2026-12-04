"""Causal common native opportunities; no outcomes, network or source authentication."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date

from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6, peer_earnings_engine, peer_filter
from semiedge.research.peer_earnings import Observation, assess
from semiedge.research.peer_meta_evaluation import _digest


@dataclass(frozen=True)
class NativeOpportunity:
    observation: Observation
    decision: peer_filter.Decision
    close: float
    atr: float

    def __post_init__(self) -> None:
        a = assess(self.observation)
        if not a.eligible or self.decision.event_id != a.event_id:
            raise ValueError("native opportunity requires matching eligible evidence")
        if self.decision.decision_at != self.observation.decision_at:
            raise ValueError("native decision clock differs from observation")
        if self.decision.features_available_at != self.observation.decision_at:
            raise ValueError("native features require the complete reaction decision clock")
        if not self.close > 0 or not self.atr > 0:
            raise ValueError("native close and ATR must be positive")
        if self.atr != self.close * self.decision.values[6]:
            raise ValueError("native ATR must come from the frozen feature vector")

    @property
    def symbol(self) -> str:
        return self.observation.peer_calendar.symbol


@dataclass(frozen=True)
class NativeDisposition:
    event_id: str
    status: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class NativePopulation:
    opportunities: tuple[NativeOpportunity, ...]
    dispositions: tuple[NativeDisposition, ...]
    candidates: tuple[peer_earnings_engine.Candidate, ...]

    @property
    def source_population_sha256(self) -> str:
        return _digest(
            {
                "candidates": sorted(
                    [
                        {
                            "observation": c.observation.model_dump(),
                            "receipt_usable": c.receipt_usable,
                        }
                        for c in self.candidates
                    ],
                    key=_digest,
                ),
                "dispositions": sorted(
                    [asdict(d) for d in self.dispositions], key=lambda row: row["event_id"]
                ),
            }
        )

    @property
    def decisions(self) -> tuple[peer_filter.Decision, ...]:
        return tuple(o.decision for o in self.opportunities)

    @property
    def feature_exclusions(self) -> tuple[peer_filter.FeatureExclusion, ...]:
        observations = {assess(c.observation).event_id: c.observation for c in self.candidates}
        return tuple(
            peer_filter.FeatureExclusion(
                d.event_id,
                observations[d.event_id].decision_at,
                "evidence_ineligible" if d.status == "excluded_input" else d.status,
            )
            for d in self.dispositions
            if d.status in ("excluded_input", "missing_or_invalid_feature")
        )


def prepare(
    candidates: Sequence[peer_earnings_engine.Candidate],
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
) -> NativePopulation:
    """Dedup before features, without fallback or consulting execution-window prices."""
    cal = TradingCalendar("XNYS")
    if not sessions or sessions != cal.sessions_in_range(sessions[0], sessions[-1]):
        raise ValueError("native inputs require a complete XNYS calendar")
    rows = peer_earnings_engine._rows(candidates)
    calendars: dict[tuple[str, object], str] = {}
    for candidate in candidates:
        obs = candidate.observation
        key = obs.peer_calendar.symbol, obs.decision_at
        value = obs.peer_calendar.model_dump_json()
        if key in calendars and calendars[key] != value:
            raise ValueError("conflicting peer calendar at one decision")
        calendars[key] = value
    observations = {assess(c.observation).event_id: c.observation for c in candidates}
    opportunities, dispositions = [], []
    for row in sorted(rows, key=lambda r: (r["decision_at"], r["peer"], r["event_id"])):
        event_id = row["event_id"]
        if row["status"] != "pending":
            dispositions.append(NativeDisposition(event_id, row["status"], tuple(row["reasons"])))
            continue
        obs = observations[event_id]
        try:
            vector = tuple(float(v) for v in peer_filter.features(obs, bars, sessions))
        except ValueError:
            dispositions.append(NativeDisposition(event_id, "missing_or_invalid_feature"))
            continue
        i = sessions.index(row["a"])
        start = min(
            cal.session_open(sessions[i - 20]),
            obs.peer_calendar.coverage_from,
            obs.announcement.consensus_snapshot_at,
            obs.announcement.consensus.available_at,
            obs.announcement.release.available_at,
            obs.peer_calendar.evidence.available_at,
        )
        decision = peer_filter.Decision(
            event_id, "peer_earnings_v1", obs.decision_at, start, obs.decision_at, vector
        )
        close = float(bars[obs.peer_calendar.symbol].close[i])
        opportunities.append(NativeOpportunity(obs, decision, close, close * vector[6]))
        dispositions.append(NativeDisposition(event_id, "eligible"))
    return NativePopulation(tuple(opportunities), tuple(dispositions), tuple(candidates))
