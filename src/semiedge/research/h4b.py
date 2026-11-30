"""H4b engine: dip trigger and next-session outcome (spec ``docs/specifications/h4b_ml_dip.md``).

Everything not defined here is H5's (``h5.py``): the minute grid, bins, ``sigma``, VWAP, the
window, the 18 features and the cost model. Features 17-18 count H4b's own dip triggers, because
``h5.events`` is called with this module's trigger rule. A trigger and its features read only
minutes that end at or before the trigger bin's end; outcomes read later minutes, up to the
minute ending at ``close - 5 min`` of the next session. Nothing here trades.
"""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from semiedge.research import h5
from semiedge.research.h5 import Bins, Cube, Outcome

STATUSES = ("incomplete", "unfillable", "unscorable", "ok")


def triggers(c: Cube, b: Bins, sigma: np.ndarray, vwap: np.ndarray) -> np.ndarray:
    """(days, 78) bool: ``r_k <= -2 sigma`` and ``c_k < VWAP_k`` in H5's window, 5-bin cooldown."""
    with np.errstate(invalid="ignore"):
        raw = (
            h5.bin_end_allowed(b.n_bins)
            & ~np.isnan(sigma)[:, None]
            & (b.ret <= -2 * sigma[:, None])
            & (b.close < vwap)
        )
    out = np.zeros_like(raw)
    for d, k in zip(*np.nonzero(raw), strict=True):
        if not out[d, max(0, k - 5) : k].any():
            out[d, k] = True
    return out


def outcome(c: Cube, d: int, k: int, u: float) -> Outcome:  # noqa: PLR0911
    """Entry at the minute starting at the bin end; hold to ``close - 5 min`` of session d + 1.

    Status, the first that applies: incomplete (no session d + 1 in the data), unfillable (entry
    bar missing), unscorable (any scheduled minute of the hold window missing), ok.
    """
    if d + 1 >= len(c.sessions):
        return Outcome("incomplete")
    e = 5 * (k + 1)
    p = c.open[d, e]
    if np.isnan(p):
        return Outcome("unfillable")
    end_d = int(c.minutes_per_day[d])  # every minute to session d's close
    last_next = int(c.minutes_per_day[d + 1]) - h5.FLATTEN_BEFORE_CLOSE  # exclusive bound
    o, h, lo, cl = (
        np.concatenate([a[d, e:end_d], a[d + 1, :last_next]])
        for a in (c.open, c.high, c.low, c.close)
    )
    if np.isnan(o).any() or np.isnan(h).any() or np.isnan(lo).any() or np.isnan(cl).any():
        return Outcome("unscorable", entry_price=p)
    stop, target = p * math.exp(-h5.STOP_U * u), p * math.exp(h5.TARGET_U * u)
    for i in range(len(o)):  # the first minute of d + 1 is an ordinary "later" minute
        if i > 0 and o[i] <= stop:
            return Outcome("ok", float(o[i]), p)
        if i > 0 and o[i] >= target:
            return Outcome("ok", float(o[i]), p)
        if lo[i] <= stop:
            return Outcome("ok", stop, p)
        if h[i] >= target:
            return Outcome("ok", target, p)
    return Outcome("ok", float(cl[-1]), p)


def events(cubes: dict[str, Cube], *, with_outcomes: bool = True) -> pd.DataFrame:
    """Every H4b trigger with H5's 18 features, its exit session and (by default) its outcome."""
    frame = h5.events(cubes, with_outcomes=False, trigger=triggers)
    sessions = cubes[h5.STOCKS[0]].sessions
    exit_session: list[date | None] = [
        sessions[int(d) + 1] if int(d) + 1 < len(sessions) else None for d in frame["day"]
    ]
    frame["exit_session"] = pd.Series(exit_session, index=frame.index, dtype=object)
    if with_outcomes:
        frame = attach_outcomes(cubes, frame)
    return frame


def attach_outcomes(cubes: dict[str, Cube], ev: pd.DataFrame) -> pd.DataFrame:
    """Status, R at both costs and the label; kept apart so V can be scored before outcomes."""
    status, r, r_stress = [], [], []
    for sym, d, k, u in zip(ev["symbol"], ev["day"], ev["bin"], ev["u"], strict=True):
        out = outcome(cubes[sym], int(d), int(k), float(u))
        status.append(out.status)
        ok = out.status == "ok"
        r.append(h5.r_multiple(out, float(u), h5.DECISION_COST) if ok else np.nan)
        r_stress.append(h5.r_multiple(out, float(u), h5.STRESS_COST) if ok else np.nan)
    out_frame = ev.assign(status=pd.Series(status, index=ev.index, dtype=object),
                          R=pd.Series(r, index=ev.index, dtype=float),
                          R_stress=pd.Series(r_stress, index=ev.index, dtype=float))  # fmt: skip
    out_frame["y"] = (out_frame["R"] > 0).astype(int)
    return out_frame
