"""Frozen peer study on synthetic prices, including explicit causal negative controls."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6
from semiedge.research import peer_earnings as p
from semiedge.research import peer_earnings_engine as e

CAL = TradingCalendar("XNYS")
SESSIONS = CAL.sessions_in_range(date(2022, 12, 30), e.TEST_END)
TEST_SESSIONS = CAL.sessions_in_range(e.TEST_START, e.TEST_END)
DAY = date(2024, 1, 8)
INDEX = SESSIONS.index(DAY)


def candidate(
    day: date = DAY,
    announcer: str = "NVDA",
    peer: str = "AMD",
    surprise: float = 1.0,
    usable: bool = True,
) -> e.Candidate:
    published = CAL.session_open(day) - timedelta(hours=1)
    close = CAL.session_close(day)
    quarter = datetime(day.year, ((day.month - 1) // 3) * 3 + 1, 1, tzinfo=published.tzinfo)
    obj = p.Observation(
        announcement=p.Announcement(
            symbol=announcer,
            fiscal_period=str(day),
            published_at=published,
            reported_eps=1.0 + surprise,
            estimated_eps=1.0,
            reported_basis="GAAP",
            estimated_basis="GAAP",
            consensus_snapshot_at=published - timedelta(hours=1),
            release=p.Evidence(source="synthetic release", sha256="a" * 64, available_at=published),
            consensus=p.Evidence(
                source="synthetic consensus",
                sha256="b" * 64,
                available_at=published - timedelta(minutes=30),
            ),
        ),
        peer_calendar=p.PeerCalendar(
            symbol=peer,
            evidence=p.Evidence(source="synthetic calendar", sha256="c" * 64, available_at=close),
            coverage_from=quarter,
            coverage_through=close,
            published_reports=(),
            next_report_at=close + timedelta(days=90),
        ),
        decision_at=close + timedelta(minutes=15),
        origin="historical_import",
    )
    return e.Candidate(obj, usable)


def bars() -> dict[str, h6.Bars]:
    n = len(SESSIONS)
    result = {}
    for symbol in ("NVDA", "AMD", "INTC", "SMH", "SPY"):
        result[symbol] = h6.Bars(
            np.full(n, 100.0),
            np.full(n, 1000.0),
            np.full(n, 1.0),
            np.full(n, 100.0),
            np.full(n, 1e6),
        )
    result["NVDA"].close[INDEX] = 110.0
    result["AMD"].close[INDEX + 5] = 108.0
    result["SMH"].close[INDEX + 5] = 102.0
    return result


def missing(b: h6.Bars, j: int) -> None:
    for field in h6.FIELDS:
        getattr(b, field)[j] = np.nan


def test_exact_gate_clocks_costs_and_paired_sector_control() -> None:
    b = bars()
    row = e.score([candidate()], b, SESSIONS).iloc[0]
    assert row["status"] == "ok"
    assert bool(row["rule"])
    assert not bool(row["sector"])
    expected = math.log(108 / 100) - math.log(102 / 100) - 0.002
    assert row["r"] == pytest.approx(expected)
    assert row["r_stress"] == pytest.approx(expected - 0.002)
    assert row["own_net"] == pytest.approx(math.log(1.08) - 0.002)
    assert row["spy_net"] == row["own_net"]
    assert row["paired"] == row["r"]
    b["SMH"].close[INDEX] = 103.0  # both gates now enter exactly the same trade
    assert e.score([candidate()], b, SESSIONS).iloc[0]["paired"] == 0


@pytest.mark.parametrize("origin", ["forward_observation", "historical_import"])
def test_forward_era_event_cannot_become_historical_by_relabelling(tmp_path, origin):
    obs = candidate(day=date(2026, 12, 3)).observation.model_copy(update={"origin": origin})
    path = p.record(tmp_path / origin, obs)
    assert not p.read_receipt(path)[1]
    payload = json.loads(path.read_bytes())["payload"]
    assert payload["historical_import_before"] == p.HISTORICAL_IMPORT_BEFORE.isoformat()


def test_preopen_peer_release_is_flagged_without_changing_primary_gate():
    release = CAL.session_open(SESSIONS[INDEX + 1]) - timedelta(hours=2)
    frame = e.score([candidate()], bars(), SESSIONS, {"AMD": [release]})
    result = e.evaluate(frame, TEST_SESSIONS)
    assert bool(frame.iloc[0]["contaminated"])
    assert bool(frame.iloc[0]["rule"])
    assert result["rule_events"] == 1
    assert result["contaminated_ok_events"] == 1
    assert result["uncontaminated_sensitivity"]["rule"]["n"] == 0
    assert result["uncontaminated_sensitivity"]["mean_paired"] is None


def test_report_at_decision_does_not_become_unexpected_hold_contamination():
    obs = candidate().observation
    frame = e.score([candidate()], bars(), SESSIONS, {"AMD": [obs.decision_at]})
    assert not bool(frame.iloc[0]["contaminated"])


@pytest.mark.parametrize("surprise", [-1.0, 0.0])
def test_positive_surprise_is_strict(surprise: float) -> None:
    assert not bool(e.score([candidate(surprise=surprise)], bars(), SESSIONS).iloc[0]["rule"])


@pytest.mark.parametrize("surprise", [-1.0, 0.0])
def test_known_false_surprise_is_not_an_unknown_coverage_candidate(surprise):
    bad = bars()
    missing(bad["NVDA"], INDEX)
    frame = e.score([candidate(surprise=surprise)], bad, SESSIONS)
    assert frame.iloc[0]["rule"] == False  # noqa: E712 - numpy Boolean
    combined = pd.concat([e.score([candidate()], bars(), SESSIONS), frame], ignore_index=True)
    combined.loc[1, "event_id"] = "synthetic-distinct-excluded-event"
    assert e.evaluate(combined, TEST_SESSIONS)["unscorable_share"] == 0.0


def test_peer_spike_does_not_decide_announcer_signal() -> None:
    b = bars()
    before = e.score([candidate()], b, SESSIONS).iloc[0]
    b["AMD"].close[INDEX] = 300.0
    b["AMD"].close[INDEX + 5] = 50.0  # reverse the future outcome
    after = e.score([candidate()], b, SESSIONS).iloc[0]
    assert (before["ear"], before["rule"], before["sector"]) == (
        after["ear"],
        after["rule"],
        after["sector"],
    )
    assert after["r"] < before["r"]


@pytest.mark.parametrize("symbol", ["NVDA", "AMD", "SPY", "SMH"])
@pytest.mark.parametrize("offset", [-1, 0, 3, 5])
def test_any_required_missing_row_is_counted(symbol: str, offset: int) -> None:
    b = bars()
    missing(b[symbol], INDEX + offset)
    row = e.score([candidate()], b, SESSIONS).iloc[0]
    expected = "no_reaction" if symbol != "AMD" and offset <= 0 else "unscorable"
    assert row["status"] == expected
    if offset > 0 or symbol == "AMD":
        assert row["rule"] is not None
        assert bool(row["rule"])
    else:
        assert row["rule"] is None
    assert row["r"] is None


def test_absent_symbol_and_partial_invalid_row_are_distinct() -> None:
    b = bars()
    del b["AMD"]
    assert e.score([candidate()], b, SESSIONS).iloc[0]["status"] == "unscorable"
    b = bars()
    b["AMD"].open[INDEX + 1] = np.nan
    with pytest.raises(ValueError, match="cleaned"):
        e.score([candidate()], b, SESSIONS)


def test_deduplication_before_reaction_no_fallback_or_order_dependence() -> None:
    first = candidate(announcer="INTC")
    second = candidate(announcer="NVDA")
    b = bars()
    missing(b["INTC"], INDEX)
    a = e.score([first, second], b, SESSIONS).set_index("announcer")
    other = e.score([second, first], b, SESSIONS).set_index("announcer")
    assert a.loc["INTC", "status"] == "no_reaction"
    assert a.loc["NVDA", "status"] == "duplicate_peer_decision"
    pd.testing.assert_frame_equal(a.sort_index(), other.sort_index())


def test_unusable_receipt_does_not_compete_or_read_missing_prices() -> None:
    frame = e.score([candidate(announcer="INTC", usable=False), candidate()], bars(), SESSIONS)
    assert list(frame["status"]) == ["excluded_input", "ok"]
    assert frame.iloc[0]["rule"] is None
    assert "receipt_unusable" in frame.iloc[0]["reasons"]


def test_unexpected_realized_earnings_flags_but_never_excludes() -> None:
    plain = e.score([candidate()], bars(), SESSIONS)
    flagged = e.score(
        [candidate()], bars(), SESSIONS, {"AMD": [CAL.session_open(SESSIONS[INDEX + 2])]}
    )
    assert bool(flagged.iloc[0]["contaminated"])
    pd.testing.assert_frame_equal(
        plain.drop(columns="contaminated"), flagged.drop(columns="contaminated")
    )


def test_incomplete_and_outside_window_and_duplicate_identity() -> None:
    late = SESSIONS[-1]
    assert e.score([candidate(late)], bars(), SESSIONS).iloc[0]["status"] == "incomplete"
    old = date(2022, 12, 30)
    assert e.score([candidate(old)], bars(), SESSIONS).iloc[0]["status"] == "outside_window"
    with pytest.raises(ValueError, match="duplicate event"):
        e.score([candidate(), candidate()], bars(), SESSIONS)
    with pytest.raises(ValueError, match="calendar"):
        e.score([], bars(), SESSIONS[:-1])


def test_empty_evaluation_fails_closed_and_serializes_without_nan() -> None:
    result = e.evaluate(e.score([], {}, SESSIONS), TEST_SESSIONS)
    assert result["verdict"] == "FAILED INPUT"
    assert result["rule_events"] == 0
    assert result["rule_lower_95"] is None
    json.dumps(result, allow_nan=False)


def test_paired_bootstrap_zero_control_and_no_minimum_relaxation() -> None:
    b = bars()
    b["SMH"].close[INDEX] = 103.0
    scored = e.score([candidate()], b, SESSIONS)
    result = e.evaluate(scored, TEST_SESSIONS)
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["mean_paired"] == 0
    assert result["paired_lower_95"] == 0
    assert not result["gates"]["incremental_sector"]


def test_unknown_reaction_and_missing_future_are_coverage_failures() -> None:
    for offset in (0, 3):
        b = bars()
        missing(b["NVDA"], INDEX + offset)
        result = e.evaluate(e.score([candidate()], b, SESSIONS), TEST_SESSIONS)
        assert result["verdict"] == "FAILED INPUT"
        assert result["unscorable_share"] == 1


@pytest.mark.parametrize("field", ["paired", "r", "rule", "status"])
def test_forged_score_table_refused(field: str) -> None:
    scored = e.score([candidate()], bars(), SESSIONS)
    bad = {"paired": 999.0, "r": float("nan"), "rule": None, "status": "pretend_ok"}
    scored[field] = scored[field].astype(object)
    scored.at[0, field] = bad[field]
    with pytest.raises(ValueError, match=r"endpoint|finite|Boolean|status"):
        e.evaluate(scored, TEST_SESSIONS)


def test_planted_repeated_signal_pass_and_negative_control_fail() -> None:
    # Deterministic planted fixture verifies the full fixed gates without market data.
    rows = []
    for i, day in enumerate(TEST_SESSIONS[::5]):
        row = e.score([candidate()], bars(), SESSIONS).iloc[0].to_dict()
        row.update(event_id=str(i), a=day, decision_at=CAL.session_close(day), peer="AMD")
        rows.append(row)
    planted = pd.DataFrame(rows, columns=list(e.COLUMNS))
    result = e.evaluate(planted, TEST_SESSIONS)
    assert result["verdict"] == "PASS"
    # Fixed identical price path, but no advantage over the sector-only rule.
    planted["sector"] = True
    planted["paired"] = 0.0
    assert e.evaluate(planted, TEST_SESSIONS)["verdict"] == "FAIL"


@pytest.mark.parametrize("conflict", ["eps", "period"])
def test_peer_expansion_cannot_change_issuer_evidence_or_fiscal_period(conflict: str) -> None:
    original = candidate()
    other = candidate(peer="INTC")
    announcement = other.observation.announcement
    changes = {"reported_eps": 9.0} if conflict == "eps" else {"fiscal_period": "different-quarter"}
    observation = other.observation.model_copy(
        update={
            "announcement": announcement.model_copy(update=changes),
        }
    )
    other = replace(other, observation=observation)
    with pytest.raises(ValueError, match="conflicting"):
        e.score([original, other], {}, SESSIONS)
