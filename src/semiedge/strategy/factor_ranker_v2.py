"""Deterministic cross-sectional scorer and buffered selector for `factor_ranker_v2`.

Specification: `docs/specifications/factor_ranker_v2.md` (PR #288).
Three equal-weight, sector-neutralized pillars:
  1. Quality: Cash-Based Operating Profitability (`CbOP`, fallback R&D-adjusted `OP/A`)
  2. Value: `EBIT / EV`
  3. Momentum: `MOM_12_7` (total return from `m-12` to `m-7`, skipping most recent 6 months)

Raw factor values are winsorized inside each sector group *before* computing
sample mean and std (`ddof=1`) using robust `median ± 3.0 * (1.4826 * MAD)`
(fallback `p5/p95` when `MAD == 0`), keeping small sector groups outlier-proof.
Zero learned parameters, zero lookahead.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date

import numpy as np

TARGET_K = 30
HOLD_RANK_LIMIT = 60
MIN_GROUP_SIZE = 10
MAD_SCALE = 1.4826
MAD_CLIP_Z = 3.0
FALLBACK_WINSOR_LOW = 0.05
FALLBACK_WINSOR_HIGH = 0.95
MIN_RAW_PRICE = 5.0
MIN_DOLLAR_VOL_60D = 5_000_000.0
MIN_HISTORY_BARS = 252
MAX_FILING_STALENESS_DAYS = 180


@dataclass(frozen=True)
class CandidateRow:
    symbol: str
    issuer_id: str
    sector_group: str
    is_us_gaap_10q: bool
    excluded_sic_or_ma: bool
    raw_close: float
    median_dollar_vol_60d: float
    history_bars: int
    latest_filed_date: date | None
    cbop: float | None
    op_a_fallback: float | None
    ebit_ev: float | None
    mom_12_7: float | None
    ev: float | None
    assets: float | None


@dataclass(frozen=True)
class RankingResult:
    decision_session: date
    ranked_symbols: tuple[str, ...]
    scores: dict[str, float]
    factor_zscores: dict[str, tuple[float, float, float]]
    sector_counts: dict[str, int]
    exclusions: dict[str, int]
    quality_fallback_count: int


@dataclass(frozen=True)
class _Eligible:
    symbol: str
    sector: str
    quality: float
    value: float
    momentum: float
    used_quality_fallback: bool


def _is_finite_number(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def _winsorized_zscores(values: Sequence[float]) -> list[float]:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size < 2 or not np.isfinite(arr).all():
        raise ValueError("group requires at least 2 finite observations")
    median = float(np.median(arr))
    mad = float(np.median(np.abs(arr - median)))
    if mad > 0.0:
        half_width = MAD_CLIP_Z * MAD_SCALE * mad
        lo, hi = median - half_width, median + half_width
    else:
        lo_q, hi_q = np.quantile(arr, [FALLBACK_WINSOR_LOW, FALLBACK_WINSOR_HIGH])
        lo, hi = float(lo_q), float(hi_q)
    clipped = np.clip(arr, lo, hi)
    mean = float(clipped.mean())
    std = float(clipped.std(ddof=1))
    if not math.isfinite(std) or std == 0.0:
        raise ValueError("zero cross-sectional variance after winsorization")
    return [float((x - mean) / std) for x in clipped]


def _check_liquidity_and_filing(row: CandidateRow, decision_session: date) -> str | None:
    if not math.isfinite(row.raw_close) or row.raw_close < MIN_RAW_PRICE:
        return "raw_price_lt_5"
    if (
        not math.isfinite(row.median_dollar_vol_60d)
        or row.median_dollar_vol_60d < MIN_DOLLAR_VOL_60D
    ):
        return "dollar_vol_lt_5m"
    if row.history_bars < MIN_HISTORY_BARS:
        return "short_history"
    if (
        row.latest_filed_date is None
        or (decision_session - row.latest_filed_date).days > MAX_FILING_STALENESS_DAYS
    ):
        return "stale_filing"
    if (
        not _is_finite_number(row.assets)
        or float(row.assets) <= 0.0  # type: ignore[arg-type]
        or not _is_finite_number(row.ev)
        or float(row.ev) <= 0.0  # type: ignore[arg-type]
    ):
        return "non_positive_ev_or_assets"
    return None


def _build_eligible(row: CandidateRow) -> _Eligible | str:
    if _is_finite_number(row.cbop):
        quality = float(row.cbop)  # type: ignore[arg-type]
        used_fallback = False
    elif _is_finite_number(row.op_a_fallback):
        quality = float(row.op_a_fallback)  # type: ignore[arg-type]
        used_fallback = True
    else:
        return "missing_quality"
    if not _is_finite_number(row.ebit_ev):
        return "missing_value"
    if not _is_finite_number(row.mom_12_7):
        return "missing_momentum"
    return _Eligible(
        symbol=row.symbol,
        sector=row.sector_group.strip() or "other",
        quality=quality,
        value=float(row.ebit_ev),  # type: ignore[arg-type]
        momentum=float(row.mom_12_7),  # type: ignore[arg-type]
        used_quality_fallback=used_fallback,
    )


def _filter_and_dedup(
    rows: Sequence[CandidateRow],
    decision_session: date,
) -> tuple[list[_Eligible], dict[str, int], int]:
    exclusions: Counter[str] = Counter()
    seen_symbols: set[str] = set()
    by_issuer: dict[str, list[CandidateRow]] = defaultdict(list)

    for row in rows:
        if row.symbol in seen_symbols:
            raise ValueError(f"duplicate symbol in candidate rows: {row.symbol}")
        seen_symbols.add(row.symbol)
        if not row.is_us_gaap_10q:
            exclusions["non_us_gaap_or_excluded_form"] += 1
            continue
        if row.excluded_sic_or_ma:
            exclusions["excluded_sic_or_ma"] += 1
            continue
        if row.latest_filed_date is not None and row.latest_filed_date >= decision_session:
            raise ValueError(
                f"{row.symbol}: future/same-day filing {row.latest_filed_date} "
                f">= {decision_session}"
            )
        by_issuer[row.issuer_id].append(row)

    eligible: list[_Eligible] = []
    quality_fallback_count = 0
    for issuer_rows in by_issuer.values():
        issuer_rows.sort(
            key=lambda r: (
                -(r.median_dollar_vol_60d if math.isfinite(r.median_dollar_vol_60d) else -1.0),
                r.symbol,
            )
        )
        exclusions["duplicate_issuer"] += len(issuer_rows) - 1
        row = issuer_rows[0]
        reject = _check_liquidity_and_filing(row, decision_session)
        if reject is not None:
            exclusions[reject] += 1
            continue
        built = _build_eligible(row)
        if isinstance(built, str):
            exclusions[built] += 1
            continue
        quality_fallback_count += int(built.used_quality_fallback)
        eligible.append(built)

    clean_exclusions = {k: v for k, v in sorted(exclusions.items()) if v > 0}
    return eligible, clean_exclusions, quality_fallback_count


def score_universe(
    rows: Sequence[CandidateRow],
    decision_session: date,
    *,
    min_group_size: int = MIN_GROUP_SIZE,
) -> RankingResult:
    """Apply eligibility checks, sector pooling, robust MAD winsorization, and rank."""
    if type(min_group_size) is not int or min_group_size < 2:
        raise ValueError("min_group_size must be an int >= 2")

    eligible, exclusions, fallback_count = _filter_and_dedup(rows, decision_session)
    if len(eligible) < 2:
        raise ValueError(f"insufficient eligible securities to score: {len(eligible)}")

    raw_counts = Counter(e.sector for e in eligible)
    grouped: dict[str, list[_Eligible]] = defaultdict(list)
    for item in eligible:
        bucket = item.sector if raw_counts[item.sector] >= min_group_size else "other"
        grouped[bucket].append(item)

    if "other" in grouped and len(grouped["other"]) < 2:
        raise ValueError(
            f"pooled 'other' sector group has fewer than 2 names: {len(grouped['other'])}"
        )

    scores: dict[str, float] = {}
    zscores: dict[str, tuple[float, float, float]] = {}
    sector_counts: dict[str, int] = {}

    for sector in sorted(grouped):
        items = sorted(grouped[sector], key=lambda x: x.symbol)
        sector_counts[sector] = len(items)
        zq = _winsorized_zscores([x.quality for x in items])
        zv = _winsorized_zscores([x.value for x in items])
        zm = _winsorized_zscores([x.momentum for x in items])
        for item, q_val, v_val, m_val in zip(items, zq, zv, zm, strict=True):
            zscores[item.symbol] = (q_val, v_val, m_val)
            scores[item.symbol] = (q_val + v_val + m_val) / 3.0

    ranked = tuple(sorted(scores, key=lambda sym: (-scores[sym], sym)))
    return RankingResult(
        decision_session=decision_session,
        ranked_symbols=ranked,
        scores=scores,
        factor_zscores=zscores,
        sector_counts=sector_counts,
        exclusions=exclusions,
        quality_fallback_count=fallback_count,
    )


def select_buffered_targets(
    ranked_symbols: Sequence[str],
    held_symbols: AbstractSet[str],
    *,
    target_k: int = TARGET_K,
    hold_rank_limit: int = HOLD_RANK_LIMIT,
) -> dict[str, float]:
    """Build equal-weight targets with hysteresis (`buy <= target_k`, `hold <= hold_rank_limit`)."""
    if type(target_k) is not int or target_k < 1:
        raise ValueError("target_k must be a positive int")
    if type(hold_rank_limit) is not int or hold_rank_limit < target_k:
        raise ValueError("hold_rank_limit must be an int >= target_k")
    if len(ranked_symbols) != len(set(ranked_symbols)):
        raise ValueError("ranked_symbols must contain unique symbols")
    if len(ranked_symbols) < target_k:
        raise ValueError(
            f"insufficient ranked symbols ({len(ranked_symbols)}) for target_k={target_k}"
        )

    kept = [
        sym
        for rank_idx, sym in enumerate(ranked_symbols, start=1)
        if rank_idx <= hold_rank_limit and sym in held_symbols
    ]
    selected: list[str] = kept[:target_k]
    selected_set = set(selected)
    for sym in ranked_symbols:
        if len(selected) >= target_k:
            break
        if sym not in selected_set:
            selected.append(sym)
            selected_set.add(sym)

    return dict.fromkeys(selected, 1.0 / target_k)


def equal_weight_universe(ranked_symbols: Sequence[str]) -> Mapping[str, float]:
    """Return equal weights across all eligible symbols (`UnivEW` comparator)."""
    if not ranked_symbols:
        raise ValueError("ranked_symbols must be non-empty")
    return dict.fromkeys(ranked_symbols, 1.0 / len(ranked_symbols))
