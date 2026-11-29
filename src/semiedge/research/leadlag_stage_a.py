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
    minutes_per_day: np.ndarray  # bars in each session's calendar grid (early closes < 390)


def build_panel(
    frames: dict[str, pd.DataFrame], symbols: tuple[str, ...], sessions: list[date],
    calendar: TradingCalendar,
) -> Panel:  # fmt: skip
    """Minute returns on the session grid; zero-volume bars count as missing (plan, Data)."""
    returns: dict[str, np.ndarray] = {}
    grids = [session_bar_starts(calendar, s, minutes=1) for s in sessions]
    minutes_per_day = np.array([len(g) for g in grids])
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
    return Panel(sessions, returns, minutes_per_day)


def pair_factor(
    panel: Panel, stocks: tuple[str, ...], a: str, b: str, *, minimum: int = MIN_FACTOR
) -> np.ndarray:
    others = [panel.returns[s] for s in stocks if s not in (a, b)]
    stack = np.stack(others)  # (k, days, MINUTES)
    count = np.sum(~np.isnan(stack), axis=0)
    total = np.nansum(stack, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = total / count
    mean[count < minimum] = np.nan
    return np.asarray(mean, dtype=float)


def residuals(
    y: np.ndarray,
    q: np.ndarray,
    s: np.ndarray | None,
    minutes_per_day: np.ndarray,
    *,
    complete_share: float = 1.0,
) -> tuple[np.ndarray, dict[str, int]]:
    """``y - X beta_d`` with ``beta_d`` fitted on the previous BETA_SESSIONS days only.

    Training uses complete minutes m >= 1 (F-276). A session is complete when every one of its
    calendar minutes 1..M-1 has the target and every regressor (F-277). A day is skipped, and the
    reason counted (F-280), without history, with fewer than MIN_BETA_SESSIONS complete sessions in
    the window, or when the window's design matrix has a condition number above MAX_COND (F-278).
    """
    days = y.shape[0]
    cols = [np.ones_like(y), q] if s is None else [np.ones_like(y), q, s]
    x = np.stack(cols, axis=-1)  # (days, MINUTES, k)
    ok = ~np.isnan(y) & np.all(~np.isnan(x), axis=-1)
    train = ok.copy()
    train[:, 0] = False  # the opening minute is scored, never trained on
    x0 = np.where(train[..., None], x, 0.0)
    y0 = np.where(train, y, 0.0)
    xtx = np.einsum("dmi,dmj->dij", x0, x0)  # per-day sufficient statistics
    xty = np.einsum("dmi,dm->di", x0, y0)
    # version 1: complete_share=1.0 (every minute); version 2 (plan change log): 0.95
    complete = np.array(
        [bool(train[d, 1 : minutes_per_day[d]].mean() >= complete_share) for d in range(days)],
        dtype=bool,
    )
    betas, skipped = _rolling_betas(xtx, xty, complete, days)
    out = np.full_like(y, np.nan)
    for d in np.flatnonzero(~np.isnan(betas[:, 0])):
        fit = x[d] @ betas[d]
        out[d] = np.where(ok[d], y[d] - fit, np.nan)
    skipped["scored_days"] = int(np.any(~np.isnan(out), axis=1).sum())
    return out, skipped


def rolling_betas(
    y: np.ndarray,
    q: np.ndarray,
    s: np.ndarray | None,
    minutes_per_day: np.ndarray,
    *,
    complete_share: float = 1.0,
) -> np.ndarray:
    """Each day's definition-4 coefficients ``(a, bQ[, bS])``; NaN rows on skipped days."""
    days = y.shape[0]
    cols = [np.ones_like(y), q] if s is None else [np.ones_like(y), q, s]
    x = np.stack(cols, axis=-1)
    ok = ~np.isnan(y) & np.all(~np.isnan(x), axis=-1)
    train = ok.copy()
    train[:, 0] = False
    x0 = np.where(train[..., None], x, 0.0)
    y0 = np.where(train, y, 0.0)
    xtx = np.einsum("dmi,dmj->dij", x0, x0)
    xty = np.einsum("dmi,dm->di", x0, y0)
    complete = np.array(
        [bool(train[d, 1 : minutes_per_day[d]].mean() >= complete_share) for d in range(days)],
        dtype=bool,
    )
    return _rolling_betas(xtx, xty, complete, days)[0]


def _rolling_betas(
    xtx: np.ndarray, xty: np.ndarray, complete: np.ndarray, days: int
) -> tuple[np.ndarray, dict[str, int]]:
    betas = np.full((days, xtx.shape[1]), np.nan)
    skipped = {"no_history": min(days, BETA_SESSIONS), "few_complete_sessions": 0,
               "ill_conditioned": 0}  # fmt: skip
    for d in range(BETA_SESSIONS, days):
        window = slice(d - BETA_SESSIONS, d)  # strictly before day d
        if complete[window].sum() < MIN_BETA_SESSIONS:
            skipped["few_complete_sessions"] += 1
            continue
        a = xtx[window].sum(axis=0)  # every usable training minute of the 20 sessions (F-288)
        b = xty[window].sum(axis=0)
        # cond(X) = sqrt(cond(X'X)) for the stacked design of the window's complete sessions
        if not np.isfinite(a).all() or np.sqrt(np.linalg.cond(a)) > MAX_COND:
            skipped["ill_conditioned"] += 1
            continue
        betas[d] = np.linalg.solve(a, b)
    return betas, skipped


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
        r = cov / np.sqrt(vx * vy)
        varies = (vx > 1e-10 * sxx / n) & (vy > 1e-10 * syy / n)  # zero variance up to rounding
    r = np.where(varies & np.isfinite(r), r, np.nan)  # F-296: never inf or 0 from no variance
    return np.asarray(r, dtype=float)


def bootstrap_days(days: int, *, b: int = BOOTSTRAP, seed: int = SEED) -> np.ndarray:
    """Day indices for ``b`` resamples, shared by every pair (synchronous resampling)."""
    return np.random.default_rng(seed).integers(0, days, size=(b, days))


def xcorr(
    x: np.ndarray, y: np.ndarray, draws: np.ndarray, lags: tuple[int, ...] = LAGS
) -> dict[str, Any]:
    stats = _day_stats(x, y, lags)
    n_by_lag = stats[:, :, 0].sum(axis=0)
    if not (n_by_lag > 2).all():  # F-280: a relation with no aligned data is reported, not raised
        return {"lags": list(lags), "empty": True, "n_by_lag": [int(v) for v in n_by_lag],
                "n_by_day_and_lag": stats[:, :, 0].astype(int).tolist()}  # fmt: skip
    point = _corr(stats.sum(axis=0))
    if not np.isfinite(point).any():  # F-290: e.g. a zero-variance series
        return {"lags": list(lags), "undefined": True, "reason": "no finite correlation",
                "n_by_lag": [int(v) for v in n_by_lag],
                "n_by_day_and_lag": stats[:, :, 0].astype(int).tolist()}  # fmt: skip
    boot = np.stack([_corr(stats[idx].sum(axis=0)) for idx in draws])
    lo, hi = np.nanpercentile(boot, [2.5, 97.5], axis=0)
    best = int(np.nanargmax(np.abs(point)))
    return {
        "lags": list(lags),
        "corr": [round(float(v), 5) for v in point],
        "lo": [round(float(v), 5) for v in lo],
        "hi": [round(float(v), 5) for v in hi],
        "n_by_lag": [int(v) for v in n_by_lag],  # F-279: aligned pairs at each lag
        "n_by_day_and_lag": stats[:, :, 0].astype(int).tolist(),  # F-298: days x lags
        "peak_lag": lags[best],
        "peak_corr": round(float(point[best]), 5),
        "peak_ci": [round(float(lo[best]), 5), round(float(hi[best]), 5)],
    }


def to_five(r: np.ndarray) -> np.ndarray:
    """Sum minute values into 5-minute blocks; a block with any missing minute is missing."""
    days, m = r.shape
    blocks = r[:, : m - m % 5].reshape(days, m // 5, 5)
    return blocks.sum(axis=2)  # NaN propagates


def contemporaneous(
    series: dict[str, np.ndarray], symbols: tuple[str, ...], rows: np.ndarray
) -> tuple[pd.DataFrame, dict[str, list[int]]]:
    """Correlation matrix over the selected days, and aligned observations per pair per day."""
    mat = pd.DataFrame(index=list(symbols), columns=list(symbols), dtype=float)
    counts: dict[str, list[int]] = {}
    for a in symbols:
        for b in symbols:
            xa, yb = series[a][rows], series[b][rows]
            ok = ~np.isnan(xa) & ~np.isnan(yb)
            x, y = xa[ok], yb[ok]
            defined = ok.sum() > 2 and np.std(x) > 0 and np.std(y) > 0
            mat.loc[a, b] = float(np.corrcoef(x, y)[0, 1]) if defined else np.nan
            if a < b:
                counts[f"{a}|{b}"] = [int(v) for v in ok.sum(axis=1)]
    return mat, counts
