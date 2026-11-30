# H4b feasibility counts (counts only, no outcome)

Computed 2026-11-30, before the H4b spec, on block D (2019-01-02..2022-12-30). They decide only
whether a model can be trained on the design; no return, label, outcome or model was computed.
Only the printed lines below were inspected.

## Code identity and inputs

- Run from a checkout of `main` at `e035c3d`. `src/semiedge/research/h5.py` was last changed by
  `1f5f7a8` (git blob `dc9100daa7ae6c3c92217067ee09232c7f0792d9`); `minute_validation.py` by `d568148`.
- Inputs: the 1-minute SIP split-adjusted bars of the 16 stocks and SMH in the local `data/`
  cache, the same files and SHA-256 manifest as H5 (`docs/research/evidence/minute-validation-discovery.md`).
- Command, from the repository root: `uv run python <script>` for each script below. The run
  used the absolute path of the main checkout's `data/`; the scripts below show it as `data`.

## Count 1: daily dip with a next-morning sector turn

Definition. Trigger on session `d` for a stock: RSI(2) of daily closes below 10, the stock's close
above its 50-session simple average, and SMH's close above its own (the `dip_v1` S1 condition).
Session closes are the last 1-minute close of each session (`h5.session_close`). A **sector turn**
on session `d + 1` exists if some 5-minute bin ending 09:45 to 12:00 has: SMH's bin close above
SMH's first 1-minute open of `d + 1`; the mean, over the other 15 stocks with a finite value (at
least 12 needed), of `ln(bin close / first open)` above 0; and the stock's own such log return
finite and at or below that mean. Missing values make a condition false. Triggers on the last
session of D are skipped.

```python
"""H4 design check: COUNTS ONLY (no returns, no outcomes) of dip triggers and next-morning turns
on block D. Printed: triggers per year, and how many have a qualifying turn bin."""
from pathlib import Path

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import h5
from semiedge.research.minute_validation import load_minute_frames

cal = TradingCalendar("XNYS")
sessions = cal.sessions_in_range(pd.Timestamp("2019-01-02").date(), pd.Timestamp("2022-12-30").date())
syms = (*h5.STOCKS, "SMH")
loaded = load_minute_frames(Path("data"), syms, feed=DataFeed.SIP,
                            adjustment=Adjustment.SPLIT)
cubes = {s: h5.cube(loaded[s][0], sessions, cal) for s in syms}
close = {s: h5.session_close(cubes[s]) for s in syms}


def rsi2(c: np.ndarray) -> np.ndarray:
    d = np.diff(c, prepend=np.nan)
    gain, loss = np.where(d > 0, d, 0.0), np.where(d < 0, -d, 0.0)
    ag, al = np.full(len(c), np.nan), np.full(len(c), np.nan)
    for t in range(2, len(c)):
        if np.isnan(c[t]) or np.isnan(c[t - 1]):
            continue
        ag[t] = gain[t] if np.isnan(ag[t - 1]) else (ag[t - 1] + gain[t]) / 2
        al[t] = loss[t] if np.isnan(al[t - 1]) else (al[t - 1] + loss[t]) / 2
    with np.errstate(all="ignore"):
        return np.where(al == 0, 100.0, 100 - 100 / (1 + ag / al))


sma50 = {s: pd.Series(close[s]).rolling(50, min_periods=50).mean().to_numpy() for s in syms}
r = {s: rsi2(close[s]) for s in h5.STOCKS}
smh_up = close["SMH"] > sma50["SMH"]
first_open = {s: cubes[s].open[:, 0] for s in syms}
bins = {s: h5.bins(cubes[s]) for s in syms}
trig_years: dict[int, int] = {}
turn_years: dict[int, int] = {}
for i, s in enumerate(h5.STOCKS):
    with np.errstate(invalid="ignore"):
        trig = (r[s] < 10) & (close[s] > sma50[s]) & smh_up
    for d in np.nonzero(trig)[0]:
        if d + 1 >= len(sessions):
            continue
        y = sessions[d].year
        trig_years[y] = trig_years.get(y, 0) + 1
        n = d + 1
        found = False
        for k in range(2, 30):  # bin ends 09:45 .. 12:00
            smh_c = bins["SMH"].close[n, k]
            if not (smh_c > first_open["SMH"][n]):
                continue
            others = [np.log(bins[o].close[n, k] / first_open[o][n]) for o in h5.STOCKS if o != s]
            others = [x for x in others if np.isfinite(x)]
            if len(others) < 12:
                continue
            fac = float(np.mean(others))
            own = np.log(bins[s].close[n, k] / first_open[s][n])
            if fac > 0 and np.isfinite(own) and own <= fac:
                found = True
                break
        if found:
            turn_years[y] = turn_years.get(y, 0) + 1
print("dip triggers by year:", dict(sorted(trig_years.items())), "total", sum(trig_years.values()))
print("with a turn by 12:00:", dict(sorted(turn_years.items())), "total", sum(turn_years.values()))
```

Printed output:

```
dip triggers by year: {2019: 109, 2020: 95, 2021: 95, 2022: 63} total 362
with a turn by 12:00: {2019: 48, 2020: 44, 2021: 35, 2022: 42} total 169
```

## Count 2: the H4b intraday dip trigger

Definition: the trigger of `docs/specifications/h4b_ml_dip.md` (H5's window and `sigma`,
`r_k <= -2 sigma`, `c_k < VWAP_k`, 5-bin cooldown within the session).

```python
"""H4b design check: COUNTS ONLY of intraday-dip triggers on block D (no returns, no outcomes)."""
from pathlib import Path
import numpy as np, pandas as pd
from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import h5
from semiedge.research.minute_validation import load_minute_frames
cal = TradingCalendar("XNYS")
sessions = cal.sessions_in_range(pd.Timestamp("2019-01-02").date(), pd.Timestamp("2022-12-30").date())
loaded = load_minute_frames(Path("data"), h5.STOCKS,
                            feed=DataFeed.SIP, adjustment=Adjustment.SPLIT)
years: dict[int, int] = {}
for s in h5.STOCKS:
    c = h5.cube(loaded[s][0], sessions, cal)
    b = h5.bins(c)
    sig = h5.pooled_sigma(b.ret)
    vwap, _, _ = h5.vwap_and_extremes(c)
    with np.errstate(invalid="ignore"):
        raw = (h5.bin_end_allowed(b.n_bins) & ~np.isnan(sig)[:, None]
               & (b.ret <= -2 * sig[:, None]) & (b.close < vwap))
    out = np.zeros_like(raw)
    for d, k in zip(*np.nonzero(raw), strict=True):
        if not out[d, max(0, k - 5):k].any():
            out[d, k] = True
    for d in np.nonzero(out.any(axis=1))[0]:
        y = sessions[d].year
        years[y] = years.get(y, 0) + int(out[d].sum())
print("intraday dip triggers by year:", dict(sorted(years.items())), "total", sum(years.values()))
```

Printed output:

```
intraday dip triggers by year: {2019: 2276, 2020: 2726, 2021: 2401, 2022: 2914} total 10317
```
