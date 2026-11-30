"""H6 engine: daily trigger, multi-day outcomes and features (spec
``docs/specifications/h6_ml_multiday.md``).

Every quantity for session ``d`` reads bars up to the close of ``d`` only; outcomes read the
sessions after it, which is what a label is. Nothing here trades.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from semiedge.data.quality import placeholder_mask

U60H: tuple[str, ...] = (
    "MMM", "EMR", "ETN", "ITW", "PH", "ROK", "DOV", "CMI", "PCAR", "NSC", "CSX", "UNP", "WM",
    "RSG", "GD", "NOC", "TRV", "SHW", "ECL", "APD", "NUE", "FCX", "NEM", "VMC", "MLM", "CL",
    "KMB", "GIS", "HSY", "MDLZ", "STZ", "CLX", "SYY", "KR", "DG", "ROST", "TJX", "ORLY", "AZO",
    "YUM", "CMG", "MAR", "BDX", "SYK", "MDT", "BSX", "ZBH", "CI", "HUM", "CVS", "MCK", "AEP",
    "EXC", "XEL", "SRE", "ED", "PSA", "O", "EOG", "VLO",
)  # fmt: skip
BENCH = "SPY"
HOLDS = (1, 3, 5)
SCALE = 60
VOLUME_WINDOW = 20
COOLDOWN = 4
DECISION_COST = 0.0010
STRESS_COST = 0.0020
FEATURES = tuple(f"f{i}" for i in range(1, 17))
FIELDS = ("open", "high", "low", "close", "volume")


@dataclass(frozen=True)
class Bars:
    """One symbol's daily bars on the calendar; NaN rows are missing sessions."""

    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray


@dataclass(frozen=True)
class Validation:
    off_calendar: int = 0
    duplicate_dates: int = 0
    placeholder: int = 0
    invalid: int = 0
    missing: int = 0


def clean(frame: pd.DataFrame | None, sessions: list[date]) -> tuple[Bars, Validation]:
    """Apply the spec's validation dispositions (F-623) and align to the calendar."""
    n = len(sessions)
    if frame is None or frame.empty:
        nan = np.full(n, np.nan)
        return Bars(nan, nan.copy(), nan.copy(), nan.copy(), nan.copy()), Validation(missing=n)
    f = frame.copy()
    f.index = pd.DatetimeIndex(pd.DatetimeIndex(f.index).date)
    cal = pd.DatetimeIndex([pd.Timestamp(s) for s in sessions])
    off = int((~f.index.isin(cal)).sum())
    f = f[f.index.isin(cal)]
    dup_mask = f.index.duplicated(keep=False)
    dup_dates = int(pd.Index(f.index[dup_mask]).nunique())
    f = f[~dup_mask]
    ph = placeholder_mask(f)
    o, h, lo, c = (f[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    v = f["volume"].to_numpy(dtype=float)
    with np.errstate(invalid="ignore"):
        good = (
            np.isfinite(o) & np.isfinite(h) & np.isfinite(lo) & np.isfinite(c)
            & (o > 0) & (h > 0) & (lo > 0) & (c > 0) & np.isfinite(v) & (v >= 0)
            & (h >= lo) & (o >= lo) & (o <= h) & (c >= lo) & (c <= h)
        )  # fmt: skip
    keep = good & ~ph
    f = f[keep].reindex(cal)
    arrays = [f[k].to_numpy(dtype=float) for k in FIELDS]
    missing = int(np.isnan(arrays[3]).sum())
    report = Validation(off, dup_dates, int(ph.sum()), int((~good & ~ph).sum()), missing)
    return Bars(*arrays), report


# ------------------------------------------------------------------ daily quantities


def log_return(c: np.ndarray) -> np.ndarray:
    r = np.full(len(c), np.nan)
    r[1:] = np.log(c[1:] / c[:-1])
    return r


def scale(c: np.ndarray) -> np.ndarray:
    """s_d: ddof-1 std of r over d-59..d (all 61 closes), finite and above 0, else NaN."""
    s = pd.Series(log_return(c)).rolling(SCALE, min_periods=SCALE).std(ddof=1).to_numpy()
    return np.where(np.isfinite(s) & (s > 0), s, np.nan)


def mean_close(c: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(c).rolling(n, min_periods=n).mean().to_numpy()


def full_window_return(c: np.ndarray, n: int) -> np.ndarray:
    """ln(C_d / C_{d-n}) when every close d-n..d exists."""
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    complete = pd.Series(~np.isnan(c)).rolling(n + 1, min_periods=n + 1).sum().to_numpy() == n + 1
    out[n:] = np.log(c[n:] / c[:-n])
    return np.where(complete, out, np.nan)


def median_volume(v: np.ndarray) -> np.ndarray:
    """MV_d: median of V over d-20..d-1 (all 20), above 0, else NaN."""
    m = pd.Series(v).shift(1).rolling(VOLUME_WINDOW, min_periods=VOLUME_WINDOW).median()
    m_arr = m.to_numpy()
    return np.where(np.isfinite(m_arr) & (m_arr > 0), m_arr, np.nan)


def triggers(b: Bars) -> np.ndarray:
    """The spec's trigger on each session, cooldown applied in date order."""
    r, s = log_return(b.close), scale(b.close)
    s_prev = np.r_[np.nan, s[:-1]]
    with np.errstate(invalid="ignore"):
        raw = (
            np.isfinite(r) & np.isfinite(s_prev) & np.isfinite(s)
            & (r >= 2 * s_prev)
            & (b.close > mean_close(b.close, 50))
            & (b.volume >= 1.5 * median_volume(b.volume))
        )  # fmt: skip
    out = np.zeros(len(raw), dtype=bool)
    for d in np.nonzero(raw)[0]:
        if not out[max(0, d - COOLDOWN) : d].any():
            out[d] = True
    return out


def status_and_r(
    b: Bars, spy: Bars, *, s_d: float, d: int, h: int, cost: float
) -> tuple[str, float]:
    """One status per event (F-632) and the market-adjusted R for hold ``h``."""
    n = len(b.close)
    if d + h >= n:
        return "incomplete", float("nan")  # exit after the last session in the data
    if np.isnan(b.open[d + 1]):
        return "unfillable", float("nan")
    path = slice(d + 2, d + h + 1)
    if np.isnan(b.close[d + h]) or np.isnan(b.open[path]).any() or np.isnan(b.close[path]).any():
        return "unscorable_stock", float("nan")
    if np.isnan(spy.open[d + 1]) or np.isnan(spy.close[d + h]):
        return "unscorable_benchmark", float("nan")
    stock = math.log(b.close[d + h] / b.open[d + 1])
    market = math.log(spy.close[d + h] / spy.open[d + 1])
    return "ok", (stock - market - 2 * cost) / (s_d * math.sqrt(h))


def events(bars: Mapping[str, Bars], sessions: list[date], *, with_outcomes: bool = True,
           every_stock_day: bool = False) -> pd.DataFrame:  # fmt: skip
    """Every U60H trigger with its 16 features (and, by default, outcomes for all holds).

    With ``every_stock_day`` (H6b), every eligible stock-day instead: both scales defined and a
    bar on the day. Feature 15 keeps its H6 definition either way.
    """
    for sym in (*U60H, BENCH):
        if sym not in bars:
            raise ValueError(f"{sym}: no daily bars")
    spy = bars[BENCH]
    spy_s = scale(spy.close)
    spy_r = log_return(spy.close)
    spy_20 = full_window_return(spy.close, 20)
    spy_a200 = mean_close(spy.close, 200)
    trig = {s: triggers(bars[s]) for s in U60H}
    per_day = np.sum([trig[s] for s in U60H], axis=0)
    weekday = np.array([d.weekday() for d in sessions], dtype=float)
    rows = []
    for sym in U60H:
        b = bars[sym]
        r, s = log_return(b.close), scale(b.close)
        s_prev = np.r_[np.nan, s[:-1]]
        w5, w20, w60 = (full_window_return(b.close, n) for n in (5, 20, 60))
        a20, a50, a200 = (mean_close(b.close, n) for n in (20, 50, 200))
        hi252 = pd.Series(b.high).rolling(252, min_periods=252).max().to_numpy()
        mv = median_volume(b.volume)
        prev_close = np.r_[np.nan, b.close[:-1]]
        with np.errstate(invalid="ignore", divide="ignore"):
            rng = b.high - b.low
            feats = np.column_stack([
                r / s_prev,
                w5 / (s * math.sqrt(5)), w20 / (s * math.sqrt(20)), w60 / (s * math.sqrt(60)),
                np.log(b.close / a20) / s, np.log(b.close / a50) / s, np.log(b.close / a200) / s,
                np.log(b.close / hi252) / s,
                b.volume / mv,
                np.log(b.open / prev_close) / s_prev,
                np.where(rng > 0, (b.close - b.low) / rng, np.nan),
                spy_r / spy_s,
                spy_20 / (spy_s * math.sqrt(20)),
                np.log(spy.close / spy_a200) / spy_s,
                per_day.astype(float), weekday,
            ])  # fmt: skip
        feats = np.where(np.isfinite(feats), feats, np.nan)
        if every_stock_day:
            mask = np.isfinite(s_prev) & np.isfinite(s) & ~np.isnan(b.close)
        else:
            mask = trig[sym]
        for d in np.nonzero(mask)[0]:
            row: dict[str, object] = {"symbol": sym, "day": int(d), "session": sessions[d]}
            row.update({f: float(x) for f, x in zip(FEATURES, feats[d], strict=True)})
            rows.append(row)
    frame = pd.DataFrame(rows, columns=["symbol", "day", "session", *FEATURES])
    return attach_outcomes(bars, frame) if with_outcomes else frame


def attach_outcomes(
    bars: Mapping[str, Bars], ev: pd.DataFrame, holds: tuple[int, ...] = HOLDS
) -> pd.DataFrame:
    """Per hold: status, exit day, R at both costs and the label (computed after scoring in V)."""
    out = ev.copy()
    spy = bars[BENCH]
    scales = {sym: scale(bars[sym].close) for sym in set(ev["symbol"])}
    for h in holds:
        st, r, rs = [], [], []
        for sym, d in zip(ev["symbol"], ev["day"], strict=True):
            s_d = float(scales[sym][int(d)])
            status, val = status_and_r(bars[sym], spy, s_d=s_d, d=int(d), h=h, cost=DECISION_COST)
            _, val_s = status_and_r(bars[sym], spy, s_d=s_d, d=int(d), h=h, cost=STRESS_COST)
            st.append(status)
            r.append(val)
            rs.append(val_s)
        out[f"status_{h}"] = pd.Series(st, index=ev.index, dtype=object)
        out[f"exit_day_{h}"] = ev["day"].astype(int) + h
        out[f"R_{h}"] = pd.Series(r, index=ev.index, dtype=float)
        out[f"R_stress_{h}"] = pd.Series(rs, index=ev.index, dtype=float)
        out[f"y_{h}"] = (out[f"R_{h}"] > 0).astype(int)
    return out


def hold_view(ev: pd.DataFrame, h: int) -> pd.DataFrame:
    """The H5-style columns (status, R, R_stress, y) for one hold, for the shared model code."""
    view = ev[["symbol", "day", "session", *FEATURES]].copy()
    view["status"] = ev[f"status_{h}"]
    view["exit_day"] = ev[f"exit_day_{h}"]
    view["R"] = ev[f"R_{h}"]
    view["R_stress"] = ev[f"R_stress_{h}"]
    view["y"] = ev[f"y_{h}"]
    return view
