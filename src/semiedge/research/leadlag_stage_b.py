"""Lead-lag Stage B: the predictive test on the discovery block (LEAD_LAG_RESEARCH_PLAN.md).

For one relation (leader L, follower B), leader window k and horizon h, every eligible decision
bar t of every day yields one regression row:

    y = c + beta * z_L(t,k) + g1 * z_B(t,k) + g2 * WQ(t,k) [+ g3 * WS(t,k)] + bucket dummies + u

with ``y`` B's residual return from the open of t+2 to the open of t+2+h (definition 8, primary
fill), betas from definition 4 for that day. Everything is accumulated as per-day sufficient
statistics (X'X, X'y, y'y), so the point estimate, the day-clustered standard error and every
bootstrap refit are cheap matrix products. Only past data enters a row's regressors.

Inference (plan, Stage B): ``T = beta / se`` with CR1 day-clustered ``se``; a synchronous day-block
bootstrap (the same draws for every test) gives null-centred ``T* = (beta* - beta) / se*``; a
failed refit counts as +inf. The Romano-Wolf stepdown is :func:`romano_wolf`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from semiedge.research.leadlag_stage_a import BETA_SESSIONS, MIN_FACTOR

BUCKET = 30  # minutes per time-of-day bucket; 13 in a full session
N_BUCKETS = 13
SD_MIN_VALUES = 100
Z_EVENT = 3.0
MIN_ROWS = 500
MAX_UNSCORABLE = 0.05


def window_sum(x: np.ndarray, k: int) -> np.ndarray:
    """``W(t,k) = sum_{j=t-k+1..t} x(j)`` within each day; NaN if any term is missing or t < k-1."""
    days, m = x.shape
    out = np.full((days, m), np.nan)
    if k == 1:
        return x.copy()
    view = np.lib.stride_tricks.sliding_window_view(x, k, axis=1)  # (days, m-k+1, k)
    out[:, k - 1 :] = view.sum(axis=2)  # NaN propagates
    return out


def standardise(w: np.ndarray) -> np.ndarray:
    """``W / sd`` where sd pools W in the same 30-minute bucket over the previous 20 sessions."""
    days, m = w.shape
    bucket = np.minimum(np.arange(m) // BUCKET, N_BUCKETS - 1)
    finite = ~np.isnan(w)
    w0 = np.where(finite, w, 0.0)
    n = np.zeros((days, N_BUCKETS))
    s1 = np.zeros((days, N_BUCKETS))
    s2 = np.zeros((days, N_BUCKETS))
    for b in range(N_BUCKETS):
        cols = bucket == b
        n[:, b] = finite[:, cols].sum(axis=1)
        s1[:, b] = w0[:, cols].sum(axis=1)
        s2[:, b] = (w0[:, cols] ** 2).sum(axis=1)
    out = np.full((days, m), np.nan)
    for d in range(BETA_SESSIONS, days):
        win = slice(d - BETA_SESSIONS, d)  # strictly earlier sessions
        nn, a, aa = n[win].sum(0), s1[win].sum(0), s2[win].sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            var = (aa - a * a / nn) / (nn - 1)
        sd = np.where((nn >= SD_MIN_VALUES) & (var > 0), np.sqrt(var), np.nan)
        out[d] = w[d] / sd[bucket]
    return out


@dataclass
class TestInputs:
    """Day-by-minute arrays for one relation; NaN marks anything missing."""

    e_leader: np.ndarray  # leader residual returns (definition 4)
    e_follower: np.ndarray
    r_qqq: np.ndarray  # raw QQQ minute returns
    r_factor: np.ndarray | None  # raw sector factor S_AB (None for sector/SMH-leader tests)
    log_open_b: np.ndarray  # ln O_B(m)
    log_open_q: np.ndarray
    log_open_factor_stocks: np.ndarray | None  # (stocks, days, MINUTES) ln O of factor stocks
    beta_b: np.ndarray  # (days, 3) or (days, 2): B's definition-4 coefficients (a, bQ[, bS])
    minutes_per_day: np.ndarray


@dataclass
class DayStats:
    xtx: np.ndarray  # (days, K, K)
    xty: np.ndarray  # (days, K)
    yty: np.ndarray  # (days,)
    rows: np.ndarray  # (days,)
    signals: int
    unscorable: int
    names: list[str]
    signals_by_day: np.ndarray  # F-302: every decision, scorable or not, per day
    unscorable_by_day: np.ndarray
    signal_mask: np.ndarray  # (days, MINUTES): every signal (decision) of the test
    scorable_mask: np.ndarray  # (days, MINUTES): the signals whose outcome could be scored


def _open_change(log_open: np.ndarray, start: int, h: int) -> np.ndarray:
    """``ln O(t+start+h) - ln O(t+start)`` aligned at t; NaN off the end of the day."""
    days, m = log_open.shape
    out = np.full((days, m), np.nan)
    a = start
    b = start + h
    if b < m:
        out[:, : m - b] = log_open[:, b:] - log_open[:, a : m - b + a]
    return out


def outcome(inp: TestInputs, h: int, start: int = 2) -> np.ndarray:
    """B's residual return over the trade entered at the open of t+start, held h minutes."""
    yb = _open_change(inp.log_open_b, start, h)
    yq = _open_change(inp.log_open_q, start, h)
    y = yb - inp.beta_b[:, 1:2] * yq
    if inp.log_open_factor_stocks is not None:
        changes = np.stack([_open_change(lo, start, h) for lo in inp.log_open_factor_stocks])
        present = (~np.isnan(changes)).sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            yf = np.nansum(changes, axis=0) / present
        yf[present < MIN_FACTOR] = np.nan  # same 10-name minimum as the factor itself
        y = y - inp.beta_b[:, 2:3] * yf
    return np.asarray(y, dtype=float)


def day_stats(inp: TestInputs, k: int, h: int) -> DayStats:
    days, m = inp.e_leader.shape
    z_l = standardise(window_sum(inp.e_leader, k))
    z_b = standardise(window_sum(inp.e_follower, k))
    wq = window_sum(inp.r_qqq, k)
    cols = [z_l, z_b, wq]
    names = ["z_leader", "z_follower", "WQ"]
    if inp.r_factor is not None:
        cols.append(window_sum(inp.r_factor, k))
        names.append("WS")
    t = np.arange(m)
    eligible = (t[None, :] >= 5) & (t[None, :] + 3 + h <= inp.minutes_per_day[:, None] - 1)
    signal = eligible & np.all([~np.isnan(c) for c in cols], axis=0)
    y = outcome(inp, h)
    # scorable only if the outcome exists under all three fill variants (definition 10)
    scorable = signal & ~np.isnan(y)
    for start in (1, 3):
        scorable &= ~np.isnan(outcome(inp, h, start))
    bucket = np.minimum(t // BUCKET, N_BUCKETS - 1)
    last_t = m - 1 - 3 - h  # the latest eligible decision of a full session (definition 9)
    used = [b for b in range(1, N_BUCKETS) if b * BUCKET <= last_t]  # F-312: no empty dummy
    dummies = [(bucket == b).astype(float) for b in used]
    names += [f"bucket{b}" for b in used]
    k_cols = 1 + len(cols) + len(dummies)
    xtx = np.zeros((days, k_cols, k_cols))
    xty = np.zeros((days, k_cols))
    yty = np.zeros(days)
    rows = scorable.sum(axis=1)
    for d in np.flatnonzero(rows):
        sel = scorable[d]
        x = np.column_stack(
            [np.ones(sel.sum()), *(c[d, sel] for c in cols), *(dm[sel] for dm in dummies)]
        )
        yy = y[d, sel]
        xtx[d], xty[d], yty[d] = x.T @ x, x.T @ yy, yy @ yy
    lost = signal & ~scorable
    return DayStats(xtx, xty, yty, rows, int(signal.sum()), int(lost.sum()), ["const", *names],
                    signal.sum(axis=1), lost.sum(axis=1), signal, scorable)  # fmt: skip


def _cluster(
    xtx: np.ndarray, xty: np.ndarray, weights: np.ndarray, rows: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Batched beta and CR1 day-clustered se of coefficient 1 for each weight vector (B, days).

    CR1 = G/(G-1) * (N-1)/(N-K), with N the weighted observations and G the populated day copies
    of each sample (F-303). A sample with N < MIN_ROWS or G < 2 is a failed fit (F-304).
    """
    k = xtx.shape[1]
    flat = xtx.reshape(len(xtx), k * k)
    a = (weights @ flat).reshape(-1, k, k)
    b = weights @ xty
    n_obs = weights @ rows
    g = (weights * (rows > 0)).sum(axis=1)  # each drawn copy of a populated day is a cluster
    beta = np.full((len(weights), k), np.nan)
    se = np.full(len(weights), np.nan)
    ok = (
        np.isfinite(a).all(axis=(1, 2))
        & (np.linalg.matrix_rank(a) == k)
        & (n_obs >= MIN_ROWS)
        & (g >= 2)
        & (n_obs > k)
    )
    if not ok.any():
        return beta, se
    beta[ok] = np.linalg.solve(a[ok], b[ok][..., None])[..., 0]
    e1 = np.zeros(k)
    e1[1] = 1.0
    u = np.linalg.solve(a[ok], np.broadcast_to(e1, (ok.sum(), k))[..., None])[..., 0]
    cu = xty @ u.T  # (days, B_ok): u . c_d
    mu = flat @ np.einsum("bi,bj->bij", u, beta[ok]).reshape(ok.sum(), k * k).T  # u' M_d beta
    score = cu - mu
    cr1 = g[ok] / (g[ok] - 1) * (n_obs[ok] - 1) / (n_obs[ok] - k)
    var = (weights[ok].T * score * score).sum(axis=0) * cr1
    se[ok] = np.sqrt(var)
    return beta, se


def test_statistic(stats: DayStats, draws: np.ndarray) -> dict[str, Any]:
    """Point T and the null-centred bootstrap T* for the leader coefficient."""
    days = len(stats.rows)
    rows = stats.rows.astype(float)
    share = stats.unscorable / stats.signals if stats.signals else 1.0
    base = {"rows": int(stats.rows.sum()), "signals": stats.signals,
            "unscorable": stats.unscorable, "unscorable_share": share}  # fmt: skip
    if base["rows"] < MIN_ROWS:
        return {**base, "failed": "fewer than 500 scorable observations"}
    if share > MAX_UNSCORABLE:  # F-301: definition 10's gate, inside the engine
        return {**base, "failed": f"{share:.1%} of signals unscorable (over 5%)"}
    beta, se = _cluster(stats.xtx, stats.xty, np.ones((1, days)), rows)
    if not (np.isfinite(beta[0, 1]) and np.isfinite(se[0]) and se[0] > 0):
        return {**base, "failed": "singular design"}
    weights = np.stack([np.bincount(idx, minlength=days) for idx in draws]).astype(float)
    bstar, sestar = _cluster(stats.xtx, stats.xty, weights, rows)
    with np.errstate(invalid="ignore", divide="ignore"):
        tstar = (bstar[:, 1] - beta[0, 1]) / sestar
    tstar[~np.isfinite(tstar)] = np.inf  # a failed refit only makes rejection harder
    return {**base, "beta": float(beta[0, 1]), "se": float(se[0]),
            "t": float(beta[0, 1] / se[0]), "tstar": tstar}  # fmt: skip


def romano_wolf(t: np.ndarray, tstar: np.ndarray, *, alpha: float = 0.05) -> np.ndarray:
    """One-sided Romano-Wolf stepdown; ``t`` (n,), ``tstar`` (B, n).

    A test whose original fit failed has ``t = -inf``: it is never rejected and never enters the
    maximum (F-311). A refit that failed inside a resample is ``+inf`` in that resample only.
    """
    fitted = np.isfinite(t)
    rejected = np.zeros(len(t), dtype=bool)
    while True:
        remaining = ~rejected & fitted
        if not remaining.any():
            break
        crit = np.quantile(tstar[:, remaining].max(axis=1), 1 - alpha, method="higher")
        new = remaining & (t > crit)
        if not new.any():
            break
        rejected |= new
    return rejected


def oos_sse(stats: DayStats, train: np.ndarray, test: np.ndarray) -> tuple[float, float]:
    """Test-day SSE of the full and the restricted (no z_leader) model, fitted on train days."""

    def sse(cols: np.ndarray) -> float:
        a = stats.xtx[train][:, cols][:, :, cols].sum(0)
        b = stats.xty[train][:, cols].sum(0)
        beta = np.linalg.solve(a, b)
        m = stats.xtx[test][:, cols][:, :, cols].sum(0)
        c = stats.xty[test][:, cols].sum(0)
        return float(stats.yty[test].sum() - 2 * beta @ c + beta @ m @ beta)

    k = stats.xtx.shape[1]
    return sse(np.arange(k)), sse(np.array([i for i in range(k) if i != 1]))


def walk_forward(stats: DayStats, folds: list[tuple[np.ndarray, np.ndarray]]) -> dict[str, Any]:
    """Per-fold ``1 - SSE_full/SSE_restricted`` and the same with the scored years pooled."""
    try:
        sses = [oos_sse(stats, tr, te) for tr, te in folds]
    except np.linalg.LinAlgError:
        return {"per_fold": None, "pooled": None, "passes": False, "undefined": "singular fold"}
    if any(r <= 0 for _, r in sses):
        return {"per_fold": None, "pooled": None, "passes": False, "undefined": "zero SSE"}
    per_fold = [1.0 - f / r for f, r in sses]
    pooled = 1.0 - sum(f for f, _ in sses) / sum(r for _, r in sses)
    passes = sum(v > 0 for v in per_fold) >= 2 and pooled > 0
    return {"per_fold": per_fold, "pooled": pooled, "passes": passes}
