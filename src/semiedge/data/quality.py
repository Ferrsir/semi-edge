"""Shared bar-validity rule (recovery audit §6; the SMCI placeholder-bar failure class).

Vendors fill non-trading periods (delistings, pre-merger shells) with placeholder bars whose high
equals their low on almost no volume. A zero ATR on such bars once produced +363R trades, so every
consumer treats these bars as missing. This module is the one place the rule lives; new research
code must call it instead of re-implementing it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PLACEHOLDER_MAX_VOLUME = 1_000.0


def placeholder_mask(frame: pd.DataFrame) -> np.ndarray:
    """True where a bar is not a usable trading observation.

    That is zero (or negative) volume, or a flat bar (high equal to low) on volume under
    ``PLACEHOLDER_MAX_VOLUME``. The mask never modifies ``frame``.
    """
    volume = frame["volume"].to_numpy(dtype="float64")
    flat = frame["high"].to_numpy(dtype="float64") == frame["low"].to_numpy(dtype="float64")
    return np.asarray((volume <= 0) | (flat & (volume < PLACEHOLDER_MAX_VOLUME)), dtype=bool)
