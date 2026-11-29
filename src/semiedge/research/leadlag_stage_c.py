"""Lead-lag Stage C: the economic event study for relations that pass Stage B (plan, Stage C).

Pure functions: the caller supplies standardised signals (from Stage B's helpers), B's log open
prices and, when quotes exist, a half-spread function. Nothing here fetches data or trades.

* Long event at t: ``z_leader >= 3`` and ``|z_follower| < 1``; short event: ``z_leader <= -3``
  and ``|z_follower| < 1`` (descriptive only). Long and short events have separate cooldowns of
  30 minutes per relation, k and h.
* Outcome: ``10,000 * ln(exit / entry) - cost_in - cost_out`` in bps, entry at the open of
  t+offset and exit at the open of t+offset+h; offset 2 is primary, 1 optimistic, 3 delayed.
* Cost per side: ``spread_part + 5`` bps; ``spread_part`` is the quoted half-spread when quotes
  are supplied (with the same-day median fallback, and a day without any accepted quote dropping
  its events), else 5 bps and the result is labelled "cost assumed, not measured".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from semiedge.research.leadlag_stage_a import SEED
from semiedge.research.leadlag_stage_b import Z_EVENT

COOLDOWN = 30
DECISION_COST = 5.0
ASSUMED_SPREAD = 5.0
MIN_EVENTS = 300
MIN_DAYS = 60
BEST_DAYS = 5
MAX_BEST_SHARE = 0.25
BOOTSTRAP = 1000


@dataclass(frozen=True)
class Event:
    day: int
    t: int
    sign: int  # +1 long, -1 short (descriptive)


def find_events(z_leader: np.ndarray, z_follower: np.ndarray, eligible: np.ndarray) -> list[Event]:
    """Events in time order with separate long and short cooldowns (plan, Stage C)."""
    out: list[Event] = []
    days, _ = z_leader.shape
    for d in range(days):
        last = {1: -(10**9), -1: -(10**9)}
        for t in np.flatnonzero(eligible[d]):
            zl, zf = z_leader[d, t], z_follower[d, t]
            if not (np.isfinite(zl) and np.isfinite(zf)) or abs(zf) >= 1:
                continue
            sign = 1 if zl >= Z_EVENT else -1 if zl <= -Z_EVENT else 0
            if sign and t >= last[sign] + COOLDOWN:
                out.append(Event(d, int(t), sign))
                last[sign] = int(t)
    return out


def gross_bps(log_open: np.ndarray, ev: Event, h: int, offset: int) -> float | None:
    """``10,000 * ln(O(t+offset+h) / O(t+offset))``; None when either open is missing."""
    _, m = log_open.shape
    a, b = ev.t + offset, ev.t + offset + h
    if b >= m:
        return None
    lo, hi = log_open[ev.day, a], log_open[ev.day, b]
    if not (np.isfinite(lo) and np.isfinite(hi)):
        return None
    return float(10_000 * (hi - lo))


HalfSpread = Callable[[Event, int], float | None]  # (event, minute index) -> half-spread bps


def net_returns(
    events: list[Event],
    log_open: np.ndarray,
    h: int,
    *,
    offset: int = 2,
    fixed: float = DECISION_COST,
    half_spread: HalfSpread | None = None,
) -> dict[str, Any]:
    """Net bps per long event plus the reasons events were dropped."""
    dropped = {"unscorable": 0, "no_quote_that_day": 0}
    rows: list[tuple[int, float]] = []
    quoted: dict[int, list[float]] = {}
    pending: list[tuple[Event, float, float | None, float | None]] = []
    for ev in events:
        if ev.sign != 1:
            continue
        g = gross_bps(log_open, ev, h, offset)
        if g is None:
            dropped["unscorable"] += 1
            continue
        if half_spread is None:
            pending.append((ev, g, ASSUMED_SPREAD, ASSUMED_SPREAD))
            continue
        s_in, s_out = half_spread(ev, ev.t + offset), half_spread(ev, ev.t + offset + h)
        for s in (s_in, s_out):
            if s is not None:
                quoted.setdefault(ev.day, []).append(s)
        pending.append((ev, g, s_in, s_out))
    for ev, g, s_in, s_out in pending:
        median = float(np.median(quoted[ev.day])) if quoted.get(ev.day) else None
        cin = s_in if s_in is not None else median
        cout = s_out if s_out is not None else median
        if cin is None or cout is None:
            dropped["no_quote_that_day"] += 1
            continue
        rows.append((ev.day, g - (cin + fixed) - (cout + fixed)))
    return {
        "days": np.array([r[0] for r in rows], dtype=int),
        "net": np.array([r[1] for r in rows], dtype=float),
        "dropped": dropped,
        "cost": "assumed, not measured" if half_spread is None else "quoted half-spread + fixed",
    }


def _day_bootstrap_means(days: np.ndarray, net: np.ndarray, *, seed: int = SEED) -> np.ndarray:
    """Mean per event over resamples of whole days (synchronous with every other resample)."""
    uniq, inv = np.unique(days, return_inverse=True)
    sums = np.bincount(inv, weights=net)
    counts = np.bincount(inv)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(uniq), size=(BOOTSTRAP, len(uniq)))
    return np.asarray(sums[draws].sum(axis=1) / counts[draws].sum(axis=1), dtype=float)


def gates(primary: dict[str, Any], delayed: dict[str, Any]) -> dict[str, Any]:
    """C1..C5 at the decision cost; every input statistic is reported with the verdict."""
    days, net = primary["days"], primary["net"]
    n, n_days = len(net), len(np.unique(days))
    if n == 0:
        return {"events": 0, "days": 0, "passes": False, "failed": ["C3: no events"]}
    mean = float(net.mean())
    lower = float(np.percentile(_day_bootstrap_means(days, net), 5))
    day_net: dict[int, float] = {}
    for d, x in zip(days, net, strict=True):
        day_net[int(d)] = day_net.get(int(d), 0.0) + float(x)
    best = sorted(day_net, key=lambda d: day_net[d], reverse=True)[:BEST_DAYS]
    rest = net[~np.isin(days, best)]
    total = float(net.sum())
    best_share = sum(day_net[d] for d in best) / total if total > 0 else float("inf")
    delayed_mean = float(delayed["net"].mean()) if len(delayed["net"]) else float("nan")
    checks = {
        "C1": mean > 0 and lower > 0,
        "C2": bool(len(rest)) and float(rest.mean()) > 0,
        "C3": n >= MIN_EVENTS and n_days >= MIN_DAYS,
        "C4": total > 0 and best_share <= MAX_BEST_SHARE,
        "C5": np.isfinite(delayed_mean) and delayed_mean > 0,
    }
    return {
        "events": n,
        "days": n_days,
        "mean_bps": mean,
        "median_bps": float(np.median(net)),
        "lower_95_bps": lower,
        "win_rate": float((net > 0).mean()),
        "mean_without_best_days": float(rest.mean()) if len(rest) else None,
        "best_days_share": best_share,
        "delayed_mean_bps": delayed_mean,
        "checks": checks,
        "passes": all(checks.values()),
        "failed": [k for k, ok in checks.items() if not ok],
    }
