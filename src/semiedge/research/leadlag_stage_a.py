"""Lead-lag Stage A: descriptive structure on the discovery block (LEAD_LAG_RESEARCH_PLAN.md).

Stage A selects nothing. It reports correlations and cross-correlations so later stages are read
against the data's structure; a correlation at some lag is not a signal.

Definitions follow the plan exactly:

* minute return ``r(m) = ln C(m) - ln C(m-1)`` within a session, ``r(0) = ln C(0) - ln O(0)``;
  overnight returns are excluded and a missing bar leaves its return (and the next) missing;
* pair sector factor ``S_AB(m)``: equal-weight mean of ``r`` over the stocks other than A and B
  that have a return at m, missing when fewer than ``MIN_FACTOR`` are present;
* residual ``e_X = r_X - a - bQ * r_QQQ - bS * S_AB`` with OLS coefficients (intercept included)
  fitted on every complete minute of the previous ``BETA_SESSIONS`` sessions only, refit daily;
  a day is skipped for the pair when fewer than ``MIN_BETA_SESSIONS`` of those sessions are
  complete or the design's condition number exceeds ``MAX_COND``.

Cross-correlations pair ``e_A(m)`` with ``e_B(m + L)`` inside one session only. Intervals come
from a bootstrap of whole days (the same days for every pair), so dependence within a day is kept.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import session_bar_starts
from semiedge.data.quality import placeholder_mask

MINUTES = 390  # bars in a full session; early closes leave the tail missing
BETA_SESSIONS = 20
MIN_BETA_SESSIONS = 15
MIN_FACTOR = 10
MAX_COND = 1e8
LAGS = tuple(range(-10, 11))
BOOTSTRAP = 1000
SEED = 20261128


@dataclass(frozen=True)
class Panel:
    sessions: list[date]
    returns: dict[str, np.ndarray]  # symbol -> (days, MINUTES), NaN where missing


def build_panel(
    frames: dict[str, pd.DataFrame], symbols: tuple[str, ...], sessions: list[date],
    calendar: TradingCalendar,
) -> Panel:  # fmt: skip
    """Minute returns on the session grid; zero-volume bars count as missing (plan, Data)."""
    returns: dict[str, np.ndarray] = {}
    grids = [session_bar_starts(calendar, s, minutes=1) for s in sessions]
    for sym in symbols:
        out = np.full((len(sessions), MINUTES), np.nan)
        frame = frames.get(sym)
        if frame is not None:
            usable = frame[~placeholder_mask(frame)]  # shared rule: placeholders are missing
            for d, grid in enumerate(grids):
                day = usable.reindex(grid)  # missing minutes stay NaN; nothing is filled
                c = np.log(day["close"].to_numpy(dtype=float))
                o = np.log(day["open"].to_numpy(dtype=float))
                r = np.empty(len(grid))
                r[0] = c[0] - o[0]
                r[1:] = np.diff(c)  # NaN when either close is missing
                out[d, : len(grid)] = r
        returns[sym] = out
    return Panel(sessions, returns)


def pair_factor(panel: Panel, stocks: tuple[str, ...], a: str, b: str) -> np.ndarray:
    others = [panel.returns[s] for s in stocks if s not in (a, b)]
    stack = np.stack(others)  # (k, days, MINUTES)
    count = np.sum(~np.isnan(stack), axis=0)
    total = np.nansum(stack, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = total / count
    mean[count < MIN_FACTOR] = np.nan
    return mean


def residuals(y: np.ndarray, q: np.ndarray, s: np.ndarray | None) -> np.ndarray:
    """``y - X beta_d`` where ``beta_d`` is fitted on the previous BETA_SESSIONS days only."""
    days = y.shape[0]
    cols = [np.ones_like(y), q] if s is None else [np.ones_like(y), q, s]
    x = np.stack(cols, axis=-1)  # (days, MINUTES, k)
    ok = ~np.isnan(y) & np.all(~np.isnan(x), axis=-1)
    x0 = np.where(ok[..., None], x, 0.0)
    y0 = np.where(ok, y, 0.0)
    xtx = np.einsum("dmi,dmj->dij", x0, x0)  # per-day sufficient statistics
    xty = np.einsum("dmi,dm->di", x0, y0)
    complete = ok.sum(axis=1) > 0
    out = np.full_like(y, np.nan)
    for d in range(BETA_SESSIONS, days):
        window = slice(d - BETA_SESSIONS, d)  # strictly before day d
        if complete[window].sum() < MIN_BETA_SESSIONS:
            continue
        a = xtx[window].sum(axis=0)
        if not np.isfinite(a).all() or np.linalg.cond(a) > MAX_COND:
            continue
        beta = np.linalg.solve(a, xty[window].sum(axis=0))
        fit = x[d] @ beta
        out[d] = np.where(ok[d], y[d] - fit, np.nan)
    return out


def _day_stats(x: np.ndarray, y: np.ndarray, lags: tuple[int, ...]) -> np.ndarray:
    """Per day and lag: n, sum x, sum y, sum x^2, sum y^2, sum xy over pairs (x_m, y_{m+L})."""
    days, m = x.shape
    out = np.zeros((days, len(lags), 6))
    for j, lag in enumerate(lags):
        if lag >= 0:
            xa, ya = x[:, : m - lag], y[:, lag:]
        else:
            xa, ya = x[:, -lag:], y[:, : m + lag]
        ok = ~np.isnan(xa) & ~np.isnan(ya)
        xa, ya = np.where(ok, xa, 0.0), np.where(ok, ya, 0.0)
        out[:, j] = np.stack(
            [ok.sum(1), xa.sum(1), ya.sum(1), (xa * xa).sum(1), (ya * ya).sum(1), (xa * ya).sum(1)],
            axis=1,
        )
    return out


def _corr(stats: np.ndarray) -> np.ndarray:
    n, sx, sy, sxx, syy, sxy = np.moveaxis(stats, -1, 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        cov = sxy / n - (sx / n) * (sy / n)
        vx = sxx / n - (sx / n) ** 2
        vy = syy / n - (sy / n) ** 2
        return cov / np.sqrt(vx * vy)


def bootstrap_days(days: int, *, b: int = BOOTSTRAP, seed: int = SEED) -> np.ndarray:
    """Day indices for ``b`` resamples, shared by every pair (synchronous resampling)."""
    return np.random.default_rng(seed).integers(0, days, size=(b, days))


def xcorr(
    x: np.ndarray, y: np.ndarray, draws: np.ndarray, lags: tuple[int, ...] = LAGS
) -> dict[str, Any]:
    stats = _day_stats(x, y, lags)
    point = _corr(stats.sum(axis=0))
    boot = np.stack([_corr(stats[idx].sum(axis=0)) for idx in draws])
    lo, hi = np.nanpercentile(boot, [2.5, 97.5], axis=0)
    best = int(np.nanargmax(np.abs(point)))
    return {
        "lags": list(lags),
        "corr": [round(float(v), 5) for v in point],
        "lo": [round(float(v), 5) for v in lo],
        "hi": [round(float(v), 5) for v in hi],
        "n": int(stats[:, lags.index(0) if 0 in lags else 0, 0].sum()),
        "peak_lag": lags[best],
        "peak_corr": round(float(point[best]), 5),
        "peak_ci": [round(float(lo[best]), 5), round(float(hi[best]), 5)],
    }


def to_five(r: np.ndarray) -> np.ndarray:
    """Sum minute values into 5-minute blocks; a block with any missing minute is missing."""
    days, m = r.shape
    blocks = r[:, : m - m % 5].reshape(days, m // 5, 5)
    return blocks.sum(axis=2)  # NaN propagates


def contemporaneous(panel: Panel, symbols: tuple[str, ...], rows: np.ndarray) -> pd.DataFrame:
    mat = pd.DataFrame(index=list(symbols), columns=list(symbols), dtype=float)
    for a in symbols:
        for b in symbols:
            x, y = panel.returns[a][rows].ravel(), panel.returns[b][rows].ravel()
            ok = ~np.isnan(x) & ~np.isnan(y)
            mat.loc[a, b] = float(np.corrcoef(x[ok], y[ok])[0, 1]) if ok.sum() > 2 else np.nan
    return mat
