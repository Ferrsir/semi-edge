"""Synthetic unit and safety tests for `semiedge.strategy.factor_ranker_v2`."""

from __future__ import annotations

import math
from datetime import date

import pytest

from semiedge.strategy.factor_ranker_v2 import (
    CandidateRow,
    equal_weight_universe,
    score_universe,
    select_buffered_targets,
)

DECISION = date(2025, 3, 31)


def _row(
    sym: str,
    sector: str,
    idx: int,
    *,
    issuer: str | None = None,
    cbop: float | None = None,
    op_a: float | None = None,
    ebit_ev: float | None = None,
    mom: float | None = None,
    is_us_gaap: bool = True,
    excluded: bool = False,
    raw_close: float = 50.0,
    dvol: float = 20_000_000.0,
    bars: int = 300,
    filed: date | None = date(2025, 2, 15),
    ev: float | None = 1e9,
    assets: float | None = 1e9,
) -> CandidateRow:
    return CandidateRow(
        symbol=sym,
        issuer_id=issuer or sym,
        sector_group=sector,
        is_us_gaap_10q=is_us_gaap,
        excluded_sic_or_ma=excluded,
        raw_close=raw_close,
        median_dollar_vol_60d=dvol,
        history_bars=bars,
        latest_filed_date=filed,
        cbop=float(idx) if cbop is None else cbop,
        op_a_fallback=op_a,
        ebit_ev=float(idx) if ebit_ev is None else ebit_ev,
        mom_12_7=float(idx) if mom is None else mom,
        ev=ev,
        assets=assets,
    )


def _sector_panel(n_per_sector: int = 12) -> list[CandidateRow]:
    rows: list[CandidateRow] = []
    for i in range(n_per_sector):
        # Offset tech level massively vs ind to test sector neutrality!
        rows.append(_row(f"T{i:02d}", "tech", i, cbop=100.0 + i, ebit_ev=1.0 + i, mom=1.0 + i))
        rows.append(_row(f"I{i:02d}", "ind", i, cbop=1.0 + i, ebit_ev=1.0 + i, mom=1.0 + i))
    return rows


def test_sector_neutrality_prevents_level_dominance() -> None:
    res = score_universe(_sector_panel(12), DECISION, min_group_size=10)
    assert res.sector_counts == {"ind": 12, "tech": 12}
    # Top 2 must include both top tech and top industrial (tied z-scores, alpha tie break).
    assert set(res.ranked_symbols[:2]) == {"I11", "T11"}
    assert res.ranked_symbols[:2] == ("I11", "T11")
    assert math.isclose(res.scores["I11"], res.scores["T11"], abs_tol=1e-12)


def test_winsorization_before_zscore_blocks_extreme_outlier() -> None:
    rows = [_row(f"A{i:02d}", "tech", i) for i in range(1, 21)]
    rows.append(_row("OUT", "tech", 100, cbop=1_000_000.0, ebit_ev=1_000_000.0, mom=1_000_000.0))
    res = score_universe(rows, DECISION, min_group_size=10)
    # Without pre-z-score winsorization, A01 and A10 would collapse near 0.0.
    # With p1/p99 clipping, normal z-scores remain well dispersed (spread > 2.0).
    spread = res.scores["A20"] - res.scores["A01"]
    assert spread > 2.0
    assert res.ranked_symbols[0] == "OUT"


def test_exclusions_dual_class_and_cbop_fallback() -> None:
    rows = [_row(f"S{i:02d}", "tech", i) for i in range(10)]
    rows.extend(
        [
            _row("FPI", "tech", 1, is_us_gaap=False),
            _row("BNK", "tech", 1, excluded=True),
            _row("GOOG", "tech", 5, issuer="ALPHABET", dvol=50_000_000.0),
            _row("GOOGL", "tech", 5, issuer="ALPHABET", dvol=90_000_000.0),
            _row("PENNY", "tech", 1, raw_close=4.99),
            _row("ILLIQ", "tech", 1, dvol=4_999_999.0),
            _row("NEWIPO", "tech", 1, bars=251),
            _row("STALE", "tech", 1, filed=date(2024, 9, 1)),
            _row("NEGEV", "tech", 1, ev=-10.0),
            _row("NOQ", "tech", 1, cbop=float("nan"), op_a=None),
            CandidateRow(
                symbol="FBQ",
                issuer_id="FBQ",
                sector_group="tech",
                is_us_gaap_10q=True,
                excluded_sic_or_ma=False,
                raw_close=50.0,
                median_dollar_vol_60d=20_000_000.0,
                history_bars=300,
                latest_filed_date=date(2025, 2, 15),
                cbop=None,
                op_a_fallback=25.0,
                ebit_ev=25.0,
                mom_12_7=25.0,
                ev=1e9,
                assets=1e9,
            ),
        ]
    )
    res = score_universe(rows, DECISION, min_group_size=10)
    assert res.exclusions == {
        "dollar_vol_lt_5m": 1,
        "duplicate_issuer": 1,
        "excluded_sic_or_ma": 1,
        "missing_quality": 1,
        "non_positive_ev_or_assets": 1,
        "non_us_gaap_or_excluded_form": 1,
        "raw_price_lt_5": 1,
        "short_history": 1,
        "stale_filing": 1,
    }
    assert res.quality_fallback_count == 1
    assert "GOOGL" in res.scores
    assert "GOOG" not in res.scores
    assert "FBQ" in res.scores


def test_future_or_same_day_filing_raises() -> None:
    rows = [_row(f"S{i:02d}", "tech", i) for i in range(10)]
    rows.append(_row("LEAK", "tech", 1, filed=DECISION))
    with pytest.raises(ValueError, match="future/same-day filing"):
        score_universe(rows, DECISION)


def test_buffered_selection_holds_within_limit_and_fills_top_unheld() -> None:
    ranked = [f"S{i:02d}" for i in range(1, 11)]  # S01 best .. S10 worst
    held = {"S06", "S09"}  # S06 <= 6 (keep), S09 > 6 (drop)
    targets = select_buffered_targets(ranked, held, target_k=4, hold_rank_limit=6)
    assert set(targets) == {"S06", "S01", "S02", "S03"}
    assert math.isclose(sum(targets.values()), 1.0, abs_tol=1e-12)
    assert all(math.isclose(w, 0.25, abs_tol=1e-12) for w in targets.values())


def test_equal_weight_universe_sums_to_one() -> None:
    ew = equal_weight_universe(["A", "B", "C", "D"])
    assert math.isclose(sum(ew.values()), 1.0, abs_tol=1e-12)
    assert ew["A"] == 0.25
