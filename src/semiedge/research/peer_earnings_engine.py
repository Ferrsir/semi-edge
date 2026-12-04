"""Frozen peer earnings event study. Pure synthetic-testable functions; no orders or I/O."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6
from semiedge.research.peer_earnings import Observation, assess

TEST_START, TEST_END = date(2023, 1, 3), date(2026, 11, 27)
DECISION_COST, STRESS_COST = 0.001, 0.002
BLOCK, DRAWS, SEED = 20, 10_000, 20261203
MIN_EVENTS, MAX_MISSING = 150, 0.05
YEARS = (2023, 2024, 2025, 2026)
COLUMNS = (
    "event_id", "announcer", "peer", "a", "decision_at", "status", "reasons",
    "surprise", "ear", "sector_ear", "rule", "sector", "contaminated",
    "r", "r_stress", "own_net", "own_stress", "spy_net", "spy_stress", "paired",
)  # fmt: skip


@dataclass(frozen=True)
class Candidate:
    observation: Observation
    receipt_usable: bool

    def __post_init__(self) -> None:
        if type(self.receipt_usable) is not bool:
            raise ValueError("receipt usability must be a Boolean")


def _validate_bars(bars: Mapping[str, h6.Bars], n: int) -> None:
    for symbol, b in bars.items():
        arrays = [getattr(b, k) for k in h6.FIELDS]
        if any(x.shape != (n,) for x in arrays):
            raise ValueError(f"{symbol}: bars do not align with calendar")
        values = np.column_stack(arrays)
        missing = np.isnan(values).all(axis=1)
        o, high, low, close, volume = values.T
        good = (
            np.isfinite(values).all(axis=1) & (o > 0) & (close > 0) & (low > 0)
            & (high >= np.maximum(o, close)) & (low <= np.minimum(o, close))
            & (volume >= 0)
        )  # fmt: skip
        if not (missing | good).all():
            raise ValueError(f"{symbol}: bars must be cleaned complete rows or all-NaN rows")


def _present(bars: Mapping[str, h6.Bars], symbols: Sequence[str], indices: range) -> bool:
    return all(s in bars and np.isfinite(bars[s].close[list(indices)]).all() for s in symbols)


def _reaction(row: dict[str, Any], bars: Mapping[str, h6.Bars], i: int) -> bool:
    if row["surprise"] <= 0:
        row["rule"] = False
    if not _present(bars, (row["announcer"], "SPY", "SMH"), range(i - 1, i + 1)):
        return False
    spy = bars["SPY"].close
    market = math.log(spy[i]) - math.log(spy[i - 1])
    stock, sector = bars[row["announcer"]].close, bars["SMH"].close
    row["ear"] = (math.log(stock[i]) - math.log(stock[i - 1])) - market
    row["sector_ear"] = (math.log(sector[i]) - math.log(sector[i - 1])) - market
    row["rule"] = bool(row["surprise"] > 0 and row["ear"] > 0)
    row["sector"] = bool(row["sector_ear"] > 0)
    return True


def _outcome(row: dict[str, Any], bars: Mapping[str, h6.Bars], i: int) -> None:
    own = math.log(bars[row["peer"]].close[i + 5]) - math.log(bars[row["peer"]].open[i + 1])
    spy = math.log(bars["SPY"].close[i + 5]) - math.log(bars["SPY"].open[i + 1])
    smh = math.log(bars["SMH"].close[i + 5]) - math.log(bars["SMH"].open[i + 1])
    row.update(
        r=own - smh - 2 * DECISION_COST, r_stress=own - smh - 2 * STRESS_COST,
        own_net=own - 2 * DECISION_COST, own_stress=own - 2 * STRESS_COST,
        spy_net=own - spy - 2 * DECISION_COST, spy_stress=own - spy - 2 * STRESS_COST,
    )  # fmt: skip
    row["paired"] = (int(row["rule"]) - int(row["sector"])) * row["r"]


def validate_announcements(candidates: Sequence[Candidate]) -> None:
    """Peer expansion cannot change an announcement or hide a fiscal-period collision."""
    announcements: dict[tuple[str, str], str] = {}
    periods: dict[tuple[str, datetime], str] = {}
    for candidate in candidates:
        a = candidate.observation.announcement
        key = a.symbol, a.fiscal_period
        encoded = a.model_dump_json()
        if key in announcements and announcements[key] != encoded:
            raise ValueError("conflicting announcer evidence across peer rows")
        announcements[key] = encoded
        session_key = a.symbol, candidate.observation.decision_at
        if session_key in periods and periods[session_key] != a.fiscal_period:
            raise ValueError("conflicting fiscal periods at one announcer decision")
        periods[session_key] = a.fiscal_period


def _rows(candidates: Sequence[Candidate]) -> list[dict[str, Any]]:
    validate_announcements(candidates)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in candidates:
        observation = candidate.observation
        assessment = assess(observation)
        if assessment.event_id in seen:
            raise ValueError("duplicate event identity")
        seen.add(assessment.event_id)
        reasons = list(assessment.reasons)
        if not candidate.receipt_usable:
            reasons.append("receipt_unusable")
        row = dict.fromkeys(COLUMNS)
        row.update(
            event_id=assessment.event_id, announcer=observation.announcement.symbol,
            peer=observation.peer_calendar.symbol, a=assessment.reaction_session,
            decision_at=observation.decision_at, reasons=reasons,
            surprise=observation.announcement.reported_eps - observation.announcement.estimated_eps,
            contaminated=False, status="excluded_input" if reasons else "pending",
        )  # fmt: skip
        if not reasons and not TEST_START <= assessment.reaction_session <= TEST_END:
            row["status"] = "outside_window"
        rows.append(row)
    if any(not math.isfinite(row["surprise"]) for row in rows):
        raise ValueError("earnings surprise overflow")
    selected: set[tuple[str, datetime]] = set()
    for row in sorted(rows, key=lambda x: (x["announcer"], x["event_id"])):
        if row["status"] == "pending":
            key = row["peer"], row["decision_at"]
            if key in selected:
                row["status"] = "duplicate_peer_decision"
            selected.add(key)
    return rows


def score(
    candidates: Sequence[Candidate],
    bars: Mapping[str, h6.Bars],
    sessions: list[date],
    realized_reports: Mapping[str, Sequence[datetime]] | None = None,
) -> pd.DataFrame:
    """Retain every candidate. Missing future bars never alter a known entry gate."""
    cal = TradingCalendar("XNYS")
    if (
        not sessions
        or sessions[0] >= TEST_START
        or sessions[-1] != TEST_END
        or sessions != cal.sessions_in_range(sessions[0], TEST_END)
    ):
        raise ValueError("full contiguous XNYS calendar with prior reaction session required")
    reports = realized_reports if realized_reports is not None else {}
    if any(t.tzinfo is None or t.utcoffset() is None for ts in reports.values() for t in ts):
        raise ValueError("realized publication timestamps must be timezone-aware")
    rows = _rows(candidates)  # deduplicate before consulting any price or availability
    _validate_bars(bars, len(sessions))
    idx = {d: i for i, d in enumerate(sessions)}
    for row in rows:
        if row["status"] != "pending":
            continue
        i = idx[row["a"]]
        known = _reaction(row, bars, i)
        if i + 5 >= len(sessions):
            row["status"] = "incomplete"
        elif not known:
            row["status"] = "no_reaction"
        elif not _present(bars, (row["announcer"], row["peer"], "SPY", "SMH"), range(i - 1, i + 6)):
            row["status"] = "unscorable"
        else:
            row["status"] = "ok"
            _outcome(row, bars, i)
            row["contaminated"] = any(
                row["decision_at"] < t <= cal.session_close(sessions[i + 5])
                for t in reports.get(row["peer"], ())
            )
    return pd.DataFrame(rows, columns=list(COLUMNS))


def _bootstrap(frame: pd.DataFrame, sessions: list[date]) -> tuple[float, float]:
    """Paired session blocks; pooled event mean, zero when a draw contains no events."""
    values = np.zeros((len(sessions), 4))
    idx = {d: i for i, d in enumerate(sessions)}
    for row in frame.to_dict("records"):
        j = idx[row["a"]]
        values[j] += (row["r"] if row["rule"] else 0.0, int(row["rule"]), row["paired"], 1)
    rng = np.random.default_rng(SEED)
    n = len(sessions)
    statistics = np.zeros((DRAWS, 2))
    for k in range(DRAWS):
        starts = rng.integers(0, n - BLOCK + 1, math.ceil(n / BLOCK))
        pick = (starts[:, None] + np.arange(BLOCK)[None, :]).ravel()[:n]
        sums = values[pick].sum(axis=0)
        statistics[k] = (sums[0] / sums[1] if sums[1] else 0, sums[2] / sums[3] if sums[3] else 0)
    lower = np.percentile(statistics, 5, axis=0, method="linear")
    return float(lower[0]), float(lower[1])


def evaluate(frame: pd.DataFrame, sessions: list[date]) -> dict[str, Any]:
    """Frozen event gates only. No account return, portfolio drawdown or fitted model."""
    expected = TradingCalendar("XNYS").sessions_in_range(TEST_START, TEST_END)
    if sessions != expected or set(frame.columns) != set(COLUMNS):
        raise ValueError("canonical evaluation calendar and score columns required")
    _validate_scores(frame)
    ok = frame.loc[frame["status"].eq("ok")]
    signal = ok.loc[ok["rule"].eq(True)]
    population = frame.loc[frame["status"].isin(("ok", "unscorable", "no_reaction"))]
    affected = population.loc[population["rule"].eq(True) | population["rule"].isna()]
    missing = int(affected["status"].ne("ok").sum())
    coverage = missing / len(affected) if len(affected) else 1.0
    mean = float(signal["r"].mean()) if len(signal) else None
    incremental = float(ok["paired"].mean()) if len(ok) else None
    bounds = _bootstrap(ok, sessions) if len(ok) else (None, None)
    years = signal["a"].map(lambda d: d.year)
    year_means = {str(y): _mean(signal.loc[years.eq(y)], "r") for y in YEARS}
    stress = _mean(signal, "r_stress")
    gates = {
        "coverage": coverage <= MAX_MISSING,
        "sample": len(signal) >= MIN_EVENTS,
        "positive_net": mean is not None and mean > 0 and bounds[0] is not None and bounds[0] > 0,
        "incremental_sector": incremental is not None
        and incremental > 0
        and bounds[1] is not None
        and bounds[1] > 0,
        "stress": stress is not None and stress > 0,
        "years": sum(v is not None and v > 0 for v in year_means.values()) >= 3,
    }
    verdict = "PASS" if all(gates.values()) else "FAIL"
    if not gates["sample"]:
        verdict = "INCONCLUSIVE"
    if not gates["coverage"]:
        verdict = "FAILED INPUT"
    return {
        "verdict": verdict, "gates": gates, "counts": frame["status"].value_counts().to_dict(),
        "rule_events": len(signal), "all_ok_events": len(ok), "unscorable_share": coverage,
        "mean_r": mean, "rule_lower_95": bounds[0], "mean_paired": incremental,
        "paired_lower_95": bounds[1], "stress_mean_r": stress, "mean_r_by_year": year_means,
        "contaminated_ok_events": int(ok["contaminated"].sum()),
        "uncontaminated_sensitivity": {
            "note": "descriptive only; original population and gates unchanged",
            "all_ok_events": int((~ok["contaminated"].astype(bool)).sum()),
            "rule": _describe(signal.loc[~signal["contaminated"].astype(bool)]),
            "mean_paired": _mean(ok.loc[~ok["contaminated"].astype(bool)], "paired"),
        },
        "arms": {name: _describe(part) for name, part in (
            ("unfiltered", ok), ("rule", signal), ("sector", ok.loc[ok["sector"].eq(True)])
        )},
        "returns_note": "split-adjusted price returns, no dividends; events, not account returns",
    }  # fmt: skip


def _mean(frame: pd.DataFrame, column: str) -> float | None:
    return float(frame[column].mean()) if len(frame) else None


def _describe(frame: pd.DataFrame) -> dict[str, Any]:
    return {
        "n": len(frame),
        **{c: _mean(frame, c) for c in ("r", "r_stress", "own_net", "spy_net")},
    }


def _validate_scores(frame: pd.DataFrame) -> None:
    allowed = {
        "excluded_input",
        "outside_window",
        "duplicate_peer_decision",
        "incomplete",
        "no_reaction",
        "unscorable",
        "ok",
    }
    if frame["event_id"].duplicated().any() or not frame["status"].isin(allowed).all():
        raise ValueError("duplicate identity or unknown score status")
    ok = frame.loc[frame["status"].eq("ok")]
    for row in ok.to_dict("records"):
        if type(row["rule"]) is not bool or type(row["sector"]) is not bool:
            raise ValueError("scorable gates must be observed Booleans")
        if not TEST_START <= row["a"] <= TEST_END:
            raise ValueError("score outside test calendar")
        if not all(
            math.isfinite(row[c]) for c in ("r", "r_stress", "own_net", "spy_net", "paired")
        ):
            raise ValueError("scorable outcomes must be finite")
        if row["paired"] != (int(row["rule"]) - int(row["sector"])) * row["r"]:
            raise ValueError("paired endpoint does not match frozen gates")
    if ok.duplicated(subset=["peer", "decision_at"]).any():
        raise ValueError("duplicate peer/decision in evaluation")
