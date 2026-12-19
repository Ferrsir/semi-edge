"""Periodic total-return rebalance evaluator with SHY cash, 2026 statutory fees,
Newey-West HAC OLS alpha, and circular block bootstrap.

Reusable by `factor_etf_v1` and `factor_ranker_v2`. No broker/network imports,
no latched 5% drawdown halt (signal research stays separate from live account limits).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

SEC_31_RATE_2026_START = date(2026, 4, 4)
SEC_31_RATE_2026_END = date(2026, 12, 31)
SEC_31_RATE_2026 = 20.60 / 1_000_000.0
FINRA_TAF_RATE_2026 = 0.000195
FINRA_TAF_CAP = 9.79
FINRA_TAF_PAUSE_START = date(2026, 10, 1)
FINRA_TAF_PAUSE_END = date(2026, 12, 31)
CAT_RATE_2026 = 0.000003


@dataclass(frozen=True)
class FeeSchedule:
    slippage_bps_per_side: float
    apply_2026_statutory_fees: bool = True

    def __post_init__(self) -> None:
        if not math.isfinite(self.slippage_bps_per_side) or self.slippage_bps_per_side < 0.0:
            raise ValueError("slippage_bps_per_side must be finite and >= 0")


DEFAULT_FEES = FeeSchedule(slippage_bps_per_side=2.0)


@dataclass(frozen=True)
class RebalanceEvent:
    decision_session: date
    fill_session: date
    one_way_turnover: float
    transaction_cost: float
    equity_after_cost: float


@dataclass(frozen=True)
class RebalanceResult:
    equity_curve: pd.Series[float]
    period_returns: list[float]
    events: tuple[RebalanceEvent, ...]
    total_return: float
    cagr: float
    annualized_vol: float
    sharpe_vs_cash: float | None
    max_drawdown: float
    calmar: float | None
    annualized_one_way_turnover: float


@dataclass(frozen=True)
class HacOlsResult:
    alpha: float
    alpha_se: float
    alpha_t: float
    betas: tuple[float, ...]
    r_squared: float
    n_obs: int
    max_lag: int


@dataclass(frozen=True)
class BootstrapResult:
    mean: float
    ci_low_95: float
    ci_high_95: float
    p_le_zero: float
    draws: int
    block_size: int


def statutory_fee(
    trade_date: date,
    *,
    side: str,
    notional: float,
    shares: float,
) -> float:
    """Model SEC §31, FINRA TAF (with Q4 2026 pause), and CAT fees on the 2026 schedule.

    Pinned convention (``factor_etf_v1`` §5): SEC §31 applies only to sells dated inside its
    2026 effective window (zero for earlier history); TAF and CAT use the 2026 rates for all
    history. Fees are not rounded up to $0.01 per fill, and ``shares`` is derived from the
    (adjusted) bar price, so this is a close approximation, not the broker's exact charge.
    """
    if side not in ("buy", "sell"):
        raise ValueError(f"invalid side: {side!r}")
    if notional < 0.0 or shares < 0.0 or not (math.isfinite(notional) and math.isfinite(shares)):
        raise ValueError("notional and shares must be finite and >= 0")
    cat = shares * CAT_RATE_2026
    if side == "buy":
        return cat
    sec = (
        notional * SEC_31_RATE_2026
        if SEC_31_RATE_2026_START <= trade_date <= SEC_31_RATE_2026_END
        else 0.0
    )
    if FINRA_TAF_PAUSE_START <= trade_date <= FINRA_TAF_PAUSE_END:
        taf = 0.0
    else:
        taf = min(shares * FINRA_TAF_RATE_2026, FINRA_TAF_CAP)
    return sec + taf + cat


def _session_list(frame: pd.DataFrame) -> list[date]:
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing:
        raise ValueError("price frame index must be strictly sorted and unique")
    return [ts.date() if isinstance(ts, pd.Timestamp) else ts for ts in frame.index]


def _validate_weights(weights: Mapping[str, float], columns: set[str]) -> dict[str, float]:
    clean: dict[str, float] = {}
    for sym, w in weights.items():
        if sym not in columns:
            raise ValueError(f"missing price column for target symbol: {sym}")
        if not math.isfinite(w) or w < 0.0:
            raise ValueError(f"target weight for {sym} must be finite and >= 0, got {w}")
        if w > 0.0:
            clean[sym] = float(w)
    total = math.fsum(clean.values())
    if total > 1.0 + 1e-9:
        raise ValueError(f"target weights exceed 1.0 (no leverage allowed): {total}")
    return clean


def _prepare_schedule(
    schedule: Mapping[date, tuple[date, Mapping[str, float]]],
    day_to_idx: Mapping[date, int],
    columns: set[str],
    cash_symbol: str,
) -> dict[int, tuple[date, date, dict[str, float]]]:
    by_fill_idx: dict[int, tuple[date, date, dict[str, float]]] = {}
    for dec_day, (fill_day, raw_weights) in sorted(schedule.items()):
        if fill_day <= dec_day:
            raise ValueError(f"non-causal fill_session {fill_day} <= decision_session {dec_day}")
        if fill_day not in day_to_idx:
            raise ValueError(f"fill_session {fill_day} not in price frame")
        if dec_day not in day_to_idx:
            raise ValueError(f"decision_session {dec_day} not in price frame")
        idx = day_to_idx[fill_day]
        if idx != day_to_idx[dec_day] + 1:
            raise ValueError(
                f"fill_session {fill_day} is not the next session after decision_session {dec_day}"
            )
        if idx in by_fill_idx:
            raise ValueError(f"duplicate rebalance fill_session: {fill_day}")
        clean_w = _validate_weights(raw_weights, columns)
        residual = max(0.0, 1.0 - math.fsum(clean_w.values()))
        if residual > 1e-12:
            clean_w[cash_symbol] = clean_w.get(cash_symbol, 0.0) + residual
        by_fill_idx[idx] = (dec_day, fill_day, clean_w)
    return by_fill_idx


def _positive_price(frame: pd.DataFrame, row_idx: int, sym: str, day: date, label: str) -> float:
    px = float(frame.iloc[row_idx][sym])
    if not math.isfinite(px) or px <= 0.0:
        raise ValueError(f"invalid {label} price for {sym} on {day}")
    return px


def _execute_rebalance(
    opens: pd.DataFrame,
    row_idx: int,
    fill_day: date,
    dec_day: date,
    *,
    target_w: Mapping[str, float],
    shares: Mapping[str, float],
    initial_equity: float,
    fees: FeeSchedule,
) -> tuple[dict[str, float], RebalanceEvent]:
    current_vals = {
        sym: qty * _positive_price(opens, row_idx, sym, fill_day, "open")
        for sym, qty in shares.items()
    }
    gross_before = math.fsum(current_vals.values()) if shares else initial_equity
    if gross_before <= 0.0:
        raise ValueError(f"non-positive equity before rebalance on {fill_day}")
    drifted_w = {sym: val / gross_before for sym, val in current_vals.items()} if shares else {}
    all_syms = set(drifted_w) | set(target_w)
    # Treat initial 100% uninvested cash deployment as 1.0 one-way turnover.
    one_way_to = (
        0.5 * math.fsum(abs(target_w.get(s, 0.0) - drifted_w.get(s, 0.0)) for s in all_syms)
        if shares
        else math.fsum(target_w.values())
    )
    slip_rate = fees.slippage_bps_per_side / 10_000.0
    total_cost = 0.0
    for sym in sorted(all_syms):
        delta_val = (target_w.get(sym, 0.0) - drifted_w.get(sym, 0.0)) * gross_before
        if abs(delta_val) <= 1e-12:
            continue
        px = _positive_price(opens, row_idx, sym, fill_day, "open")
        traded_notional = abs(delta_val)
        total_cost += traded_notional * slip_rate
        if fees.apply_2026_statutory_fees:
            total_cost += statutory_fee(
                fill_day,
                side="buy" if delta_val > 0.0 else "sell",
                notional=traded_notional,
                shares=traded_notional / px,
            )
    equity_after = gross_before - total_cost
    if equity_after <= 0.0:
        raise ValueError(f"equity exhausted after costs on {fill_day}")
    new_shares = {
        sym: (w * equity_after) / _positive_price(opens, row_idx, sym, fill_day, "open")
        for sym, w in target_w.items()
        if w > 0.0
    }
    event = RebalanceEvent(
        decision_session=dec_day,
        fill_session=fill_day,
        one_way_turnover=one_way_to,
        transaction_cost=total_cost,
        equity_after_cost=equity_after,
    )
    return new_shares, event


def _summarize_curve(
    equity_curve: pd.Series[float],
    cash_closes: pd.Series[float],
    initial_equity: float,
    period_returns: list[float],
    events: tuple[RebalanceEvent, ...],
) -> RebalanceResult:
    final_equity = float(equity_curve.iloc[-1])
    years = len(equity_curve) / 252.0
    total_return = final_equity / initial_equity - 1.0
    cagr = (final_equity / initial_equity) ** (1.0 / years) - 1.0 if years > 0.0 else math.nan

    daily_ret = equity_curve.pct_change().dropna().to_numpy(dtype=np.float64)
    ann_vol = float(daily_ret.std(ddof=1) * math.sqrt(252.0)) if daily_ret.size >= 2 else 0.0
    cash_daily = cash_closes.pct_change().dropna().to_numpy(dtype=np.float64)
    sharpe_vs_cash: float | None = None
    if daily_ret.size >= 2 and cash_daily.size == daily_ret.size:
        excess = daily_ret - cash_daily
        ex_std = float(excess.std(ddof=1))
        if ex_std > 0.0:
            sharpe_vs_cash = float((excess.mean() / ex_std) * math.sqrt(252.0))

    max_dd = float((equity_curve / equity_curve.cummax() - 1.0).min())
    calmar = (cagr / abs(max_dd)) if max_dd < 0.0 and math.isfinite(cagr) else None
    ann_turnover = math.fsum(e.one_way_turnover for e in events) / years if years > 0.0 else 0.0
    return RebalanceResult(
        equity_curve=equity_curve,
        period_returns=period_returns,
        events=events,
        total_return=total_return,
        cagr=cagr,
        annualized_vol=ann_vol,
        sharpe_vs_cash=sharpe_vs_cash,
        max_drawdown=max_dd,
        calmar=calmar,
        annualized_one_way_turnover=ann_turnover,
    )


def simulate_periodic_rebalance(
    opens: pd.DataFrame,
    closes: pd.DataFrame,
    cash_symbol: str,
    schedule: Mapping[date, tuple[date, Mapping[str, float]]],
    *,
    initial_equity: float = 5_000.0,
    fees: FeeSchedule = DEFAULT_FEES,
) -> RebalanceResult:
    """Simulate a causal, unlevered periodic-rebalance portfolio on total-return bars."""
    if not math.isfinite(initial_equity) or initial_equity <= 0.0:
        raise ValueError("initial_equity must be finite and > 0")
    if not schedule:
        raise ValueError("schedule must be non-empty")
    open_days = _session_list(opens)
    close_days = _session_list(closes)
    if open_days != close_days or set(opens.columns) != set(closes.columns):
        raise ValueError("opens and closes must share identical sessions and columns")
    columns = set(opens.columns)
    if cash_symbol not in columns:
        raise ValueError(f"cash_symbol {cash_symbol!r} not in price columns")

    day_to_idx = {d: i for i, d in enumerate(open_days)}
    by_fill_idx = _prepare_schedule(schedule, day_to_idx, columns, cash_symbol)
    start_idx = min(by_fill_idx)

    shares: dict[str, float] = {}
    equity_points: dict[pd.Timestamp, float] = {}
    events: list[RebalanceEvent] = []
    period_returns: list[float] = []
    prev_period_equity = initial_equity

    for t in range(start_idx, len(open_days)):
        if t in by_fill_idx:
            dec_day, fill_day, target_w = by_fill_idx[t]
            shares, event = _execute_rebalance(
                opens,
                t,
                fill_day,
                dec_day,
                target_w=target_w,
                shares=shares,
                initial_equity=initial_equity,
                fees=fees,
            )
            if events:
                period_returns.append(event.equity_after_cost / prev_period_equity - 1.0)
                prev_period_equity = event.equity_after_cost
            # The first period keeps ``initial_equity`` as its base so that the cost of the
            # initial deployment is charged to it (pinned in ``factor_etf_v1`` §5).
            events.append(event)
        day_eq = math.fsum(
            qty * _positive_price(closes, t, sym, open_days[t], "close")
            for sym, qty in shares.items()
        )
        equity_points[pd.Timestamp(open_days[t])] = day_eq

    equity_curve = pd.Series(equity_points, dtype="float64", name="equity")
    period_returns.append(float(equity_curve.iloc[-1]) / prev_period_equity - 1.0)
    return _summarize_curve(
        equity_curve,
        closes[cash_symbol].iloc[start_idx:],
        initial_equity,
        period_returns,
        tuple(events),
    )


def newey_west_ols_alpha(
    strategy_excess: Sequence[float],
    benchmark_excess: Sequence[Sequence[float]],
    *,
    max_lag: int = 2,
) -> HacOlsResult:
    """Estimate OLS alpha with Bartlett-kernel Newey-West HAC standard errors.

    Pinned convention: no small-sample ``n/(n-k)`` correction (classic HC0/Newey-West).
    """
    if type(max_lag) is not int or max_lag < 0:
        raise ValueError("max_lag must be a non-negative int")
    y = np.asarray(strategy_excess, dtype=np.float64)
    b = np.asarray(benchmark_excess, dtype=np.float64)
    if y.ndim != 1 or b.ndim != 2 or y.shape[0] != b.shape[0]:
        raise ValueError("shape mismatch between strategy_excess and benchmark_excess")
    n_obs, n_factors = b.shape
    n_params = n_factors + 1
    if n_obs <= n_params:
        raise ValueError(f"need more observations than parameters ({n_obs} <= {n_params})")
    if max_lag >= n_obs:
        raise ValueError("max_lag must be strictly less than n_obs")
    if not np.isfinite(y).all() or not np.isfinite(b).all():
        raise ValueError("inputs contain non-finite values")

    x = np.column_stack([np.ones(n_obs, dtype=np.float64), b])
    xtx = x.T @ x
    if abs(float(np.linalg.det(xtx))) <= 1e-18:
        raise ValueError("singular design matrix in OLS")
    xtx_inv = np.linalg.inv(xtx)
    coef = xtx_inv @ (x.T @ y)
    resid = y - x @ coef

    score = x * resid[:, None]
    s_mat = score.T @ score
    for lag in range(1, max_lag + 1):
        weight = 1.0 - lag / (max_lag + 1.0)
        gamma = score[lag:].T @ score[:-lag]
        s_mat = s_mat + weight * (gamma + gamma.T)

    cov = xtx_inv @ s_mat @ xtx_inv
    alpha_var = float(cov[0, 0])
    if not math.isfinite(alpha_var) or alpha_var <= 0.0:
        raise ValueError("non-positive HAC alpha variance")
    alpha = float(coef[0])
    alpha_se = math.sqrt(alpha_var)
    alpha_t = alpha / alpha_se

    ss_tot = float(np.sum((y - y.mean()) ** 2))
    ss_res = float(np.sum(resid**2))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0.0 else 0.0

    return HacOlsResult(
        alpha=alpha,
        alpha_se=alpha_se,
        alpha_t=alpha_t,
        betas=tuple(float(v) for v in coef[1:]),
        r_squared=r_squared,
        n_obs=n_obs,
        max_lag=max_lag,
    )


def circular_block_bootstrap(
    diff_series: Sequence[float],
    *,
    block_size: int = 2,
    draws: int = 10_000,
    seed: int = 20261218,
) -> BootstrapResult:
    """Deterministic circular block bootstrap for paired excess-return differences.

    ``p_le_zero`` is the share of bootstrap sample means ``<= 0``. It is **not** a null-centred
    p-value (the resamples are not re-centred on zero) and must not be quoted as one.
    """
    arr = np.asarray(diff_series, dtype=np.float64)
    if arr.ndim != 1 or arr.size < 2 or not np.isfinite(arr).all():
        raise ValueError("diff_series must be 1D, finite, and have at least 2 observations")
    if type(block_size) is not int or block_size < 1 or block_size > arr.size:
        raise ValueError("block_size must be an int in [1, len(diff_series)]")
    if type(draws) is not int or draws < 1:
        raise ValueError("draws must be a positive int")

    n = arr.size
    n_blocks = math.ceil(n / block_size)
    rng = np.random.default_rng(seed)
    offsets = np.arange(block_size, dtype=np.int64)
    starts = rng.integers(0, n, size=(draws, n_blocks))
    idx = (starts[:, :, None] + offsets[None, None, :]).reshape(draws, n_blocks * block_size)[
        :, :n
    ] % n
    sample_means = arr[idx].mean(axis=1)
    lo, hi = np.quantile(sample_means, [0.025, 0.975])
    return BootstrapResult(
        mean=float(arr.mean()),
        ci_low_95=float(lo),
        ci_high_95=float(hi),
        p_le_zero=float(np.mean(sample_means <= 0.0)),
        draws=draws,
        block_size=block_size,
    )
