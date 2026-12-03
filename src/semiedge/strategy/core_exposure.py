"""Frozen daily market-exposure baseline, spec ``core_exposure_v1.md`` (#233).

Pure signal calculations; no trading, credential access or parameter optimization.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from semiedge.data.quality import placeholder_mask
from semiedge.data.schema import validate_bar_frame
from semiedge.indicators import atr, sma

SYMBOLS = ("SPY", "QQQ", "IWM")  # rank order fixed in the merged spec
VERSION = "core_exposure_v1"


@dataclass(frozen=True)
class BaselineSignal:
    symbol: str
    session: date
    close: float | None
    sma200: float | None
    atr14: float | None
    eligible: bool
    reason: str


def _defined(value: float) -> float | None:
    return float(value) if math.isfinite(value) and value > 0 else None


def daily_features(frame: pd.DataFrame, sessions: list[date]) -> pd.DataFrame:
    """Align to explicit calendar sessions; gaps/placeholder bars break rolling histories."""
    validate_bar_frame(frame)
    clean = frame.copy()
    columns = ["open", "high", "low", "close", "volume"]
    prices = clean[columns[:4]]
    valid = (
        np.isfinite(clean[columns]).all(axis=1)
        & (prices > 0).all(axis=1)
        & (clean["volume"] >= 0)
        & (clean["low"] <= prices.min(axis=1))
        & (clean["high"] >= prices.max(axis=1))
    )
    clean.loc[placeholder_mask(clean) | ~valid, columns] = math.nan
    clean = clean.reindex(pd.DatetimeIndex(sessions, name="session", dtype="datetime64[ns]"))
    clean["sma200"] = sma(clean["close"], 200)
    clean["atr14"] = atr(clean["high"], clean["low"], clean["close"], 14)
    return clean


def signal(symbol: str, session: date, row: pd.Series[float]) -> BaselineSignal:
    if symbol not in SYMBOLS:
        raise ValueError("unsupported core-exposure symbol")
    close, average, volatility = (_defined(float(row[k])) for k in ("close", "sma200", "atr14"))
    if close is None:
        reason = "missing_close"
    elif average is None:
        reason = "insufficient_history"
    elif volatility is None:
        reason = "atr_undefined"
    elif close <= average:
        reason = "below_sma200"
    else:
        reason = "eligible"
    return BaselineSignal(symbol, session, close, average, volatility, reason == "eligible", reason)
