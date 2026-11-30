"""H5 engine: trigger, outcome and features (spec ``docs/specifications/h5_ml_filter.md``).

Everything here is computed per symbol on a minute grid (sessions x 390), with NaN where a minute
is missing. A trigger and its features read only minutes that end at or before the trigger bin's
end; outcomes (labels) read later minutes, which is what a label is. Nothing here trades.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import session_bar_starts
from semiedge.data.quality import placeholder_mask
from semiedge.research.run_stage_a import STOCKS as STAGE_A_STOCKS

STOCKS: tuple[str, ...] = STAGE_A_STOCKS  # the 16 stocks of config/universe.yaml
MINUTES = 390
BINS = MINUTES // 5
SIGMA_SESSIONS = 20
SIGMA_MIN_RETURNS = 1000
VOLUME_MIN_SESSIONS = 10
FACTOR_MIN = 12
FIRST_BIN = 2  # bin end 09:45
LAST_END_MIN = 330  # 15:00 is 330 minutes after 09:30
CLOSE_BUFFER = 10  # bin end at most close - 10 min
FLATTEN_BEFORE_CLOSE = 5
HOLD = 60
STOP_U = 1.0
TARGET_U = 1.5
DECISION_COST = 0.0010
STRESS_COST = 0.0020
FEATURES = tuple(f"f{i}" for i in range(1, 19))


@dataclass(frozen=True)
class Cube:
    """One symbol's minute bars on the calendar grid; NaN where a minute is missing."""

    sessions: tuple[date, ...]
    minutes_per_day: np.ndarray  # (days,)
    open: np.ndarray  # (days, 390)
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray


def cube(frame: pd.DataFrame | None, sessions: list[date], calendar: TradingCalendar) -> Cube:
    """Place a symbol's 1-minute bars on the grid; placeholder bars count as missing."""
    days = len(sessions)
    grids = [session_bar_starts(calendar, s, minutes=1) for s in sessions]
    mpd = np.array([len(g) for g in grids])
    arrays = {
        k: np.full((days, MINUTES), np.nan) for k in ("open", "high", "low", "close", "volume")
    }
    if frame is not None and not frame.empty:
        usable = frame[~placeholder_mask(frame)]
        for d, grid in enumerate(grids):
            day = usable.reindex(grid)
            ok = day[["open", "high", "low", "close", "volume"]].notna().all(axis=1).to_numpy()
            for k, target in arrays.items():
                values = day[k].to_numpy(dtype=float)
                target[d, : len(grid)] = np.where(ok, values, np.nan)
    return Cube(tuple(sessions), mpd, **arrays)


# ------------------------------------------------------------------ bins and scales


@dataclass(frozen=True)
class Bins:
    complete: np.ndarray  # (days, 78) bool
    close: np.ndarray  # (days, 78) NaN when incomplete
    volume: np.ndarray
    ret: np.ndarray  # (days, 78) ln(c_k / c_{k-1}), NaN when undefined
    n_bins: np.ndarray  # (days,) scheduled bins in the session


def bins(c: Cube) -> Bins:
    days = len(c.sessions)
    shaped = c.close.reshape(days, BINS, 5)
    complete = ~np.isnan(shaped).any(axis=2)
    n_bins = c.minutes_per_day // 5
    in_session = np.arange(BINS)[None, :] < n_bins[:, None]
    complete &= in_session
    close = np.where(complete, shaped[:, :, 4], np.nan)
    volume = np.where(complete, c.volume.reshape(days, BINS, 5).sum(axis=2), np.nan)
    ret = np.full((days, BINS), np.nan)
    ret[:, 1:] = np.log(close[:, 1:] / close[:, :-1])
    return Bins(complete, close, volume, ret, n_bins)


def pooled_sigma(ret: np.ndarray) -> np.ndarray:
    """Per session: ddof-1 std of all valid bin returns in the 20 previous sessions (>= 1,000)."""
    valid = ~np.isnan(ret)
    x = np.where(valid, ret, 0.0)
    n, s1, s2 = valid.sum(axis=1), x.sum(axis=1), (x * x).sum(axis=1)
    out = np.full(len(ret), np.nan)
    for d in range(SIGMA_SESSIONS, len(ret)):
        w = slice(d - SIGMA_SESSIONS, d)
        cnt = n[w].sum()
        if cnt < SIGMA_MIN_RETURNS:
            continue
        mean = s1[w].sum() / cnt
        var = (s2[w].sum() - cnt * mean * mean) / (cnt - 1)
        if math.isfinite(var) and var > 0:
            out[d] = math.sqrt(var)
    return out


def session_close(c: Cube) -> np.ndarray:
    """Close of the last scheduled minute (NaN if that minute is missing)."""
    out: np.ndarray = c.close[np.arange(len(c.sessions)), c.minutes_per_day - 1]
    return out


def daily_scale(closes: np.ndarray) -> np.ndarray:
    """Per session d: ddof-1 std of ln(C_j / C_{j-1}) over sessions d-20..d-1 (all 21 closes)."""
    r = np.full(len(closes), np.nan)
    r[1:] = np.log(closes[1:] / closes[:-1])
    out = np.full(len(closes), np.nan)
    for d in range(21, len(closes)):
        w = r[d - 20 : d]
        if np.isnan(w).any():
            continue
        v = float(np.std(w, ddof=1))
        if math.isfinite(v) and v > 0:
            out[d] = v
    return out


def vwap_and_extremes(c: Cube) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """VWAP, session high and session low at each bin end, from existing minutes."""
    typical = (c.high + c.low + c.close) / 3
    pv = np.nancumsum(np.where(np.isnan(typical), 0.0, typical * c.volume), axis=1)
    vol = np.nancumsum(np.where(np.isnan(c.volume), 0.0, c.volume), axis=1)
    ends = np.arange(BINS) * 5 + 4
    with np.errstate(invalid="ignore", divide="ignore"):
        vwap = np.where(vol[:, ends] > 0, pv[:, ends] / vol[:, ends], np.nan)
    hi = np.fmax.accumulate(np.where(np.isnan(c.high), -np.inf, c.high), axis=1)[:, ends]
    lo = np.fmin.accumulate(np.where(np.isnan(c.low), np.inf, c.low), axis=1)[:, ends]
    hi = np.where(np.isfinite(hi), hi, np.nan)
    lo = np.where(np.isfinite(lo), lo, np.nan)
    return vwap, hi, lo


def cumulative_volume(c: Cube) -> np.ndarray:
    vol = np.nancumsum(np.where(np.isnan(c.volume), 0.0, c.volume), axis=1)
    return vol[:, np.arange(BINS) * 5 + 4]


def prior_median(values: np.ndarray) -> np.ndarray:
    """Per (d, k): median of values[d-20..d-1, k] ignoring NaN; NaN if < 10 or median is 0."""
    out = np.full(values.shape, np.nan)
    for d in range(SIGMA_SESSIONS, len(values)):
        w = values[d - SIGMA_SESSIONS : d]
        cnt = (~np.isnan(w)).sum(axis=0)
        with np.errstate(all="ignore"):
            med = np.nanmedian(np.where(cnt[None, :] > 0, w, 0.0), axis=0)
        ok = (cnt >= VOLUME_MIN_SESSIONS) & (med > 0)
        out[d] = np.where(ok, med, np.nan)
    return out


def window_ret(b: Bins, j: int) -> np.ndarray:
    """ln(c_k / c_{k-j}) when every bin k-j..k is complete (NaN otherwise, and when k < j)."""
    out = np.full(b.close.shape, np.nan)
    if j >= BINS:
        return out
    full = np.ones_like(b.complete[:, j:])
    for i in range(j + 1):
        full &= b.complete[:, i : BINS - j + i]
    out[:, j:] = np.where(full, np.log(b.close[:, j:] / b.close[:, :-j]), np.nan)
    return out


# ------------------------------------------------------------------ triggers and outcomes


def bin_end_allowed(n_bins: np.ndarray) -> np.ndarray:
    """(days, 78) bins whose end is in [09:45, min(15:00, close - 10 min)]."""
    k = np.arange(BINS)[None, :]
    end = 5 * (k + 1)
    limit = np.minimum(LAST_END_MIN, 5 * n_bins[:, None] - CLOSE_BUFFER)
    allowed: np.ndarray = (k >= FIRST_BIN) & (end <= limit)
    return allowed


def triggers(c: Cube, b: Bins, sigma: np.ndarray, vwap: np.ndarray) -> np.ndarray:
    """(days, 78) bool: the spec's trigger, with the 30-minute cooldown applied in bin order."""
    with np.errstate(invalid="ignore"):
        raw = (
            bin_end_allowed(b.n_bins)
            & ~np.isnan(sigma)[:, None]
            & (b.ret >= 2 * sigma[:, None])
            & (b.close > vwap)
        )
    out = np.zeros_like(raw)
    for d, k in zip(*np.nonzero(raw), strict=True):
        if not out[d, max(0, k - 5) : k].any():
            out[d, k] = True
    return out


@dataclass(frozen=True)
class Outcome:
    status: str  # "ok", "unfillable" or "unscorable"
    exit_price: float = float("nan")
    entry_price: float = float("nan")


def outcome(c: Cube, d: int, k: int, u: float) -> Outcome:  # noqa: PLR0911
    """Entry at the minute starting at the bin end; stop/target/time exit per the spec."""
    e = 5 * (k + 1)
    p = c.open[d, e]
    if np.isnan(p):
        return Outcome("unfillable")
    last = min(e + HOLD - 1, int(c.minutes_per_day[d]) - FLATTEN_BEFORE_CLOSE - 1)
    o, h, lo, cl = (a[d, e : last + 1] for a in (c.open, c.high, c.low, c.close))
    if np.isnan(o).any() or np.isnan(h).any() or np.isnan(lo).any() or np.isnan(cl).any():
        return Outcome("unscorable", entry_price=p)
    stop, target = p * math.exp(-STOP_U * u), p * math.exp(TARGET_U * u)
    for i in range(len(o)):
        if i > 0 and o[i] <= stop:
            return Outcome("ok", float(o[i]), p)
        if i > 0 and o[i] >= target:
            return Outcome("ok", float(o[i]), p)
        if lo[i] <= stop:
            return Outcome("ok", stop, p)
        if h[i] >= target:
            return Outcome("ok", target, p)
    return Outcome("ok", float(cl[-1]), p)


def r_multiple(o: Outcome, u: float, cost: float) -> float:
    return (math.log(o.exit_price / o.entry_price) - 2 * cost) / u


# ------------------------------------------------------------------ the event table


TriggerRule = Callable[[Cube, Bins, np.ndarray, np.ndarray], np.ndarray]
EVENT_COLUMNS: tuple[str, ...] = ("symbol", "session", "day", "bin", "u", *FEATURES)


def events(
    cubes: dict[str, Cube], *, with_outcomes: bool = True, trigger: TriggerRule | None = None
) -> pd.DataFrame:
    """Every trigger of the 16 stocks with its 18 features (and, by default, its outcome).

    ``trigger`` replaces H5's trigger rule (H4b passes its dip rule); features 17-18 then count
    that rule's triggers. ``None`` is H5's rule.

    The frame always has ``EVENT_COLUMNS`` (plus the outcome columns), even with no trigger.
    """
    for sym in (*STOCKS, "SMH", "QQQ"):
        if sym not in cubes:
            raise ValueError(f"{sym}: no minute data")
    first = cubes[STOCKS[0]]
    b = {s: bins(cubes[s]) for s in (*STOCKS, "SMH", "QQQ")}
    sig = {s: pooled_sigma(b[s].ret) for s in b}
    closes = {s: session_close(cubes[s]) for s in STOCKS}
    sd = {s: daily_scale(closes[s]) for s in STOCKS}
    w1 = {s: window_ret(b[s], 1) for s in b}
    w3 = {s: window_ret(b[s], 3) for s in STOCKS}
    w6 = {s: window_ret(b[s], 6) for s in b}
    w12 = {s: window_ret(b[s], 12) for s in STOCKS}
    # sector factor over the other 15 stocks (sums minus own contribution)
    stack1 = np.stack([w1[s] for s in STOCKS])
    stack6 = np.stack([w6[s] for s in STOCKS])
    s1, n1 = np.nansum(stack1, axis=0), (~np.isnan(stack1)).sum(axis=0)
    s6, n6 = np.nansum(stack6, axis=0), (~np.isnan(stack6)).sum(axis=0)
    trig, extra = {}, {}
    for s in STOCKS:
        vwap, hi, lo = vwap_and_extremes(cubes[s])
        trig[s] = (trigger or triggers)(cubes[s], b[s], sig[s], vwap)
        extra[s] = (vwap, hi, lo)
    per_bin_count = np.stack([trig[s] for s in STOCKS]).sum(axis=0)
    rows = []
    for i, s in enumerate(STOCKS):
        own1, own6 = stack1[i], stack6[i]
        with np.errstate(invalid="ignore", divide="ignore"):
            nf1 = n1 - ~np.isnan(own1)
            f1 = np.where(nf1 >= FACTOR_MIN, (s1 - np.nan_to_num(own1)) / nf1, np.nan)
            nf6 = n6 - ~np.isnan(own6)
            f6 = np.where(nf6 >= FACTOR_MIN, (s6 - np.nan_to_num(own6)) / nf6, np.nan)
        sig_f = pooled_sigma(f1)
        vwap, hi, lo = extra[s]
        rel_bar = b[s].volume / prior_median(b[s].volume)
        cum = cumulative_volume(cubes[s])
        all_done = np.logical_and.accumulate(b[s].complete, axis=1)
        rel_cum = cum / prior_median(np.where(all_done, cum, np.nan))
        c = cubes[s]
        for d, k in zip(*np.nonzero(trig[s]), strict=True):
            sigma = sig[s][d]
            ck = b[s].close[d, k]
            feats = [
                w1[s][d, k] / sigma,
                w3[s][d, k] / sigma,
                w12[s][d, k] / sigma,
                math.log(ck / vwap[d, k]) / sigma,
                math.log(ck / hi[d, k]) / sigma,
                math.log(ck / lo[d, k]) / sigma,
                (math.log(c.open[d, 0] / closes[s][d - 1]) / sd[s][d]) if d >= 1 else np.nan,
                rel_bar[d, k],
                rel_cum[d, k],
                5.0 * (k + 1),
                w1["SMH"][d, k] / sig["SMH"][d],
                w6["SMH"][d, k] / sig["SMH"][d],
                w6["QQQ"][d, k] / sig["QQQ"][d],
                f1[d, k] / sig_f[d],
                f6[d, k] / sig_f[d],
                (math.log(closes[s][d - 1] / closes[s][d - 2]) / sd[s][d]) if d >= 2 else np.nan,
                float(trig[s][d, :k].sum()),
                float(per_bin_count[d, k]),
            ]
            row: dict[str, object] = {"symbol": s, "session": first.sessions[d], "day": int(d),
                                      "bin": int(k), "u": sigma * math.sqrt(6)}  # fmt: skip
            row.update({f: float(v) for f, v in zip(FEATURES, feats, strict=True)})
            rows.append(row)
    frame = pd.DataFrame(rows, columns=list(EVENT_COLUMNS))
    if with_outcomes:
        frame = attach_outcomes(cubes, frame)
    return frame


def attach_outcomes(cubes: dict[str, Cube], ev: pd.DataFrame) -> pd.DataFrame:
    """Status, R at both costs and the label, from minutes after each trigger (F-563).

    Kept apart from ``events`` so a test can score every trigger before any outcome exists.
    """
    status, r, r_stress = [], [], []
    for sym, d, k, u in zip(ev["symbol"], ev["day"], ev["bin"], ev["u"], strict=True):
        out = outcome(cubes[sym], int(d), int(k), float(u))
        status.append(out.status)
        ok = out.status == "ok"
        r.append(r_multiple(out, float(u), DECISION_COST) if ok else np.nan)
        r_stress.append(r_multiple(out, float(u), STRESS_COST) if ok else np.nan)
    out_frame = ev.assign(status=pd.Series(status, index=ev.index, dtype=object),
                          R=pd.Series(r, index=ev.index, dtype=float),
                          R_stress=pd.Series(r_stress, index=ev.index, dtype=float))  # fmt: skip
    out_frame["y"] = (out_frame["R"] > 0).astype(int)
    return out_frame
