"""Backtest of ``xtrend_v1`` (spec ``docs/specifications/xtrend_v1.md``).

Monthly cross-asset trend: on the last session of each month, hold the top three risky ETFs by
12-month return among those beating SHY's 12-month return, one third each; empty slots go to SHY.
Orders fill at the next session's open. Benchmarks run through the same simulator.

Decisions at session ``i`` read closes up to ``i`` only (``decide`` takes the panel cut at ``i``).
Nothing here places or simulates broker orders.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.quality import placeholder_mask

# ------------------------------------------------------------------ fixed by the spec
RISKY: tuple[str, ...] = ("SPY", "QQQ", "IWM", "EFA", "EEM", "VNQ", "TLT", "IEF", "GLD", "DBC")
CASH = "SHY"
UNIVERSE: tuple[str, ...] = (*RISKY, CASH)
LOOKBACK = 252
SLOTS = 3
START = date(2016, 1, 4)
END = date(2026, 11, 27)
# F-451: 2016 has only 252 sessions from 2016-01-04, so the first month-end with 253 closes is
# the last session of January 2017; the first trade is the first open of February 2017.
FIRST_DECISION = date(2017, 1, 31)
GLD_MAX_REL_DIFF = 1e-6  # float rounding only: GLD pays no distribution
TLT_MIN_RATIO_GROWTH = 1.05  # all/split must rise over the sample; TLT pays monthly
DECISION_COST_BPS = 5.0  # half-spread 2 + slippage 3, per side
STRESS_COST_BPS = 10.0
DRAWDOWN_SHARE_OF_SPY = 0.60

Weights = dict[str, float]


class XtrendDataError(ValueError):
    """The panel breaks a fail-closed rule of the spec (missing bar, placeholder, adjustment)."""


@dataclass(frozen=True)
class Panel:
    sessions: tuple[date, ...]
    opens: pd.DataFrame  # index: sessions, columns: UNIVERSE
    closes: pd.DataFrame


def build_panel(
    daily: Mapping[str, pd.DataFrame], calendar: TradingCalendar, *, start: date, end: date
) -> tuple[Panel, dict[str, int]]:
    """Align the 11 symbols to the calendar; fail closed on any gap or placeholder bar.

    Returns the panel and the aligned row count per symbol (coverage is asserted, then reported).
    """
    sessions = tuple(calendar.sessions_in_range(start, end))
    if not sessions:
        raise XtrendDataError("no sessions in range")
    index = pd.DatetimeIndex([pd.Timestamp(s) for s in sessions])
    opens, closes, counts = {}, {}, {}
    for sym in UNIVERSE:
        frame = daily.get(sym)
        if frame is None or frame.empty:
            raise XtrendDataError(f"{sym}: no bars")
        frame = frame.copy()
        frame.index = pd.DatetimeIndex(pd.DatetimeIndex(frame.index).date)
        if frame.index.has_duplicates:
            raise XtrendDataError(f"{sym}: duplicate sessions")
        masked = placeholder_mask(frame)
        if masked.any():
            raise XtrendDataError(f"{sym}: {int(masked.sum())} placeholder bar(s)")
        aligned = frame.reindex(index)
        missing = aligned[["open", "close"]].isna().any(axis=1)
        if missing.any():
            first = aligned.index[missing.to_numpy()][0].date()
            raise XtrendDataError(f"{sym}: {int(missing.sum())} missing session(s), first {first}")
        if not {"open", "high", "low", "close"} <= set(aligned.columns):
            raise XtrendDataError(f"{sym}: open, high, low and close are required")
        prices = aligned[["open", "high", "low", "close"]].to_numpy(dtype="float64")
        if not (np.isfinite(prices).all() and (prices > 0).all()):
            raise XtrendDataError(f"{sym}: non-finite or non-positive price")
        opens[sym], closes[sym] = aligned["open"].astype(float), aligned["close"].astype(float)
        counts[sym] = len(aligned)
    return Panel(sessions, pd.DataFrame(opens), pd.DataFrame(closes)), counts


def check_dividend_adjustment(
    all_closes: Mapping[str, pd.Series], split_closes: Mapping[str, pd.Series]
) -> dict[str, float]:
    """Spec check: GLD ``all`` equals ``split`` on every session; TLT ``all``/``split`` rises.

    Returns the counted facts; raises when the vendor adjustment is not what the spec assumes.
    """
    for name, frame in (("all", all_closes), ("split", split_closes)):
        for sym in ("GLD", "TLT"):
            values = frame[sym].to_numpy(dtype="float64")
            if not (len(values) and np.isfinite(values).all() and (values > 0).all()):
                raise XtrendDataError(f"{sym} {name}: empty, non-finite or non-positive closes")
    out: dict[str, float] = {}
    gld = pd.concat([all_closes["GLD"], split_closes["GLD"]], axis=1, join="outer")
    if gld.isna().any().any():
        raise XtrendDataError("GLD: all/split sessions do not align")
    out["gld_sessions"] = float(len(gld))
    out["gld_max_rel_diff"] = float((gld.iloc[:, 0] / gld.iloc[:, 1] - 1).abs().max())
    if not out["gld_max_rel_diff"] <= GLD_MAX_REL_DIFF:
        raise XtrendDataError("GLD: dividend-adjusted closes differ from split-adjusted")
    tlt = pd.concat([all_closes["TLT"], split_closes["TLT"]], axis=1, join="outer")
    if tlt.isna().any().any():
        raise XtrendDataError("TLT: all/split sessions do not align")
    ratio = tlt.iloc[:, 0] / tlt.iloc[:, 1]
    out["tlt_sessions"] = float(len(tlt))
    out["tlt_ratio_last_over_first"] = float(ratio.iloc[-1] / ratio.iloc[0])
    # Back-adjusted series: earlier closes are lowered for later distributions, so all/split rises.
    if not out["tlt_ratio_last_over_first"] > TLT_MIN_RATIO_GROWTH:
        raise XtrendDataError("TLT: dividend adjustment missing (all/split ratio flat)")
    return out


def month_end_positions(sessions: Sequence[date]) -> list[int]:
    """Indices of the last session of each month that has a following session."""
    return [i for i in range(len(sessions) - 1) if sessions[i + 1].month != sessions[i].month]


def decide(closes_to_now: pd.DataFrame) -> Weights:
    """xtrend_v1 target weights from closes up to and including the decision session."""
    if len(closes_to_now) <= LOOKBACK:
        raise ValueError("fewer than 253 closes")
    now, then = closes_to_now.iloc[-1], closes_to_now.iloc[-1 - LOOKBACK]
    r12 = now / then - 1.0
    if r12.isna().any():
        raise XtrendDataError("undefined 12-month return")
    eligible = sorted((s for s in RISKY if r12[s] > r12[CASH]), key=lambda s: (-r12[s], s))
    chosen = eligible[:SLOTS]
    weights: Weights = dict.fromkeys(chosen, 1.0 / SLOTS)
    if len(chosen) < SLOTS:
        weights[CASH] = (SLOTS - len(chosen)) / SLOTS
    return weights


Rule = Callable[[pd.DataFrame], Weights]
CASH_KEY = "__uninvested__"


def check_weights(target: Weights, *, full: bool = True) -> None:
    """Weights are finite, non-negative, on universe symbols, and sum to 1 (``full``) or at most 1.

    F-462. A rule's target must be full; an account-view target may leave money uninvested.
    """
    if not target or any(s not in UNIVERSE for s in target):
        raise ValueError("weights must name universe symbols")
    w = list(target.values())
    total = math.fsum(w)
    if not all(math.isfinite(x) and x >= 0 for x in w):
        raise ValueError("weights must be finite and non-negative")
    if (full and abs(total - 1.0) > 1e-9) or total > 1.0 + 1e-9:
        raise ValueError("weights must sum to 1" if full else "weights must sum to at most 1")


def account_weights(target: Weights, *, max_position: float, max_gross: float) -> Weights:
    """Account-view sizing (spec, F-460): weights by symbol, each capped, then the total capped.

    The input is already combined by symbol (a dict). The remainder is uninvested cash, which is
    not in the result.
    """
    check_weights(target)
    if not (0 < max_position <= 1 and 0 < max_gross <= 1):
        raise ValueError("caps must be in (0, 1]")
    capped = {s: min(w, max_position) for s, w in target.items() if w > 0}
    total = sum(capped.values())
    scale = min(1.0, max_gross / total)
    return {s: w * scale for s, w in capped.items()}


def self_financing_value(current: Mapping[str, float], target: Weights, rate: float) -> float:
    """Post-trade value ``v`` with ``v + rate * sum(|w_s v - c_s|) == sum(c)`` (F-452).

    ``current`` holds the market value of each holding at the execution open (uninvested money
    under ``CASH_KEY``, which is never a target). Costs are charged on the notional actually
    traded, so the identity holds exactly. The left side increases strictly in ``v``; solved by
    bisection on ``[0, sum(c)]``.
    """
    check_weights(target, full=False)
    values = list(current.values())
    if not all(math.isfinite(x) and x >= 0 for x in values):
        raise ValueError("holdings must be finite and non-negative")
    total = float(sum(values))
    if not (total > 0 and math.isfinite(rate) and 0 <= rate < 1):
        raise ValueError("invalid portfolio value or cost rate")
    names = (set(target) | set(current)) - {CASH_KEY}  # uninvested money is not a trade

    def spent(v: float) -> float:
        traded = sum(abs(target.get(s, 0.0) * v - current.get(s, 0.0)) for s in names)
        return v + rate * traded

    lo, hi = 0.0, total
    for _ in range(200):
        mid = (lo + hi) / 2
        if spent(mid) > total:
            hi = mid
        else:
            lo = mid
    return lo


def simulate(
    panel: Panel,
    rule: Rule,
    *,
    cost_bps: float,
    first_decision: date,
    rebalance: bool = True,
    sizing: Callable[[Weights], Weights] | None = None,
    trades: list[tuple[date, float]] | None = None,
) -> pd.Series:
    """Equity at every close from the first execution, starting at 1.0 before costs.

    ``rule`` sees ``closes`` cut at the decision session and must return full weights. With
    ``rebalance=False`` only the first decision is executed (buy and hold). ``sizing`` maps the
    rule's weights to account weights (``account_weights``); the rest is uninvested cash. When
    ``trades`` is a list, each execution appends ``(session, traded / value)``: the notional
    bought plus sold at the open (initial purchase included, uninvested cash excluded) over the
    portfolio value at that open before costs.
    """
    sessions, opens, closes = panel.sessions, panel.opens, panel.closes
    decisions = [i for i in month_end_positions(sessions) if sessions[i] >= first_decision]
    if not rebalance:
        decisions = decisions[:1]
    if not decisions:
        raise ValueError("no decision in range")
    pending: dict[int, Weights] = {}
    for i in decisions:
        weights = rule(closes.iloc[: i + 1])
        check_weights(weights)
        pending[i + 1] = sizing(weights) if sizing is not None else weights
    shares: dict[str, float] = {}
    cash = 1.0
    equity: dict[pd.Timestamp, float] = {}
    rate = cost_bps / 10_000.0
    for t in range(decisions[0] + 1, len(sessions)):
        if t in pending:
            target = pending[t]
            current = {s: q * opens.iloc[t][s] for s, q in shares.items()}
            current[CASH_KEY] = cash
            value_after = self_financing_value(current, target, rate)
            if trades is not None:
                held = {k: v for k, v in current.items() if k != CASH_KEY}
                traded = sum(
                    abs(target.get(k, 0.0) * value_after - held.get(k, 0.0))
                    for k in set(target) | set(held)
                )
                trades.append((sessions[t], traded / math.fsum(current.values())))
            shares = {s: w * value_after / opens.iloc[t][s] for s, w in target.items() if w > 0}
            cash = value_after * (1.0 - math.fsum(target.values()))
        equity[closes.index[t]] = cash + sum(q * closes.iloc[t][s] for s, q in shares.items())
    return pd.Series(equity)


def fixed_weights(weights: Weights) -> Rule:
    def rule(_: pd.DataFrame) -> Weights:
        return dict(weights)

    return rule


B1 = fixed_weights({"SPY": 0.6, "IEF": 0.4})
B2 = fixed_weights({"SPY": 1.0})
B3 = fixed_weights({s: 1.0 / len(RISKY) for s in RISKY})
CASH_RULE = fixed_weights({CASH: 1.0})


def month_end_equity(equity: pd.Series) -> pd.Series:
    idx = pd.DatetimeIndex(equity.index)
    last = equity.groupby([idx.year, idx.month]).tail(1)
    return last


def cagr(equity: pd.Series) -> float:
    """Compound annual return from monthly returns (the same basis as ``cagr_without_best``)."""
    r = monthly_returns(equity)
    return float(np.prod(1 + r.to_numpy()) ** (12 / len(r)) - 1)


def monthly_returns(equity: pd.Series, start_value: float = 1.0) -> pd.Series:
    me = month_end_equity(equity)
    values = np.r_[start_value, me.to_numpy()]
    return pd.Series(np.diff(values) / values[:-1], index=me.index)


def sharpe_excess(equity: pd.Series, cash: pd.Series) -> float:
    r, c = monthly_returns(equity), monthly_returns(cash)
    if not r.index.equals(c.index):
        raise ValueError("strategy and cash months differ")
    x = r - c
    sd = float(x.std(ddof=1))
    return float("nan") if sd == 0 else float(x.mean() / sd * math.sqrt(12))


def max_drawdown(equity: pd.Series) -> float:
    me = month_end_equity(equity).to_numpy()
    peak = np.maximum.accumulate(np.r_[1.0, me])[1:]
    return float((me / peak - 1).min())


def cagr_without_best(equity: pd.Series, n: int = 3) -> float:
    r = monthly_returns(equity)
    kept = r.drop(r.nlargest(n).index)
    return float(np.prod(1 + kept.to_numpy()) ** (12 / len(r)) - 1)


def gates(
    *,
    strategy: pd.Series,
    b1: pd.Series,
    b2: pd.Series,
    cash: pd.Series,
    strategy_stress: pd.Series,
    b1_stress: pd.Series,
    b2_stress: pd.Series,
    cash_stress: pd.Series,
) -> dict[str, object]:
    """G1..G5 of the spec. Every series is equity at closes from the same first execution."""

    def core(s: pd.Series, b1s: pd.Series, b2s: pd.Series, cs: pd.Series) -> dict[str, bool]:
        return {
            "G1": cagr(s) > cagr(cs),
            "G2": sharpe_excess(s, cs) >= sharpe_excess(b1s, cs),
            "G3": max_drawdown(s) >= DRAWDOWN_SHARE_OF_SPY * max_drawdown(b2s),
        }

    base = core(strategy, b1, b2, cash)
    stress = core(strategy_stress, b1_stress, b2_stress, cash_stress)
    out: dict[str, object] = dict(base)
    out["G4"] = all(stress.values())
    out["G5"] = cagr_without_best(strategy) > cagr(cash)
    out["passes"] = all(bool(out[g]) for g in ("G1", "G2", "G3", "G4", "G5"))
    return out
