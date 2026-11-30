# Results: H5, machine-learning filter for intraday semiconductor signals

**Verdict: FAILED in development.** No threshold had 300 accepted events with a mean R above 0, so
by the spec's rule H5 stops before the validation block. V's 1-minute bars (2023-01-03..
2024-11-12) were never fetched and stay unread for later intraday hypotheses; V's daily bars had
already been read by earlier daily strategies, so its broad daily outcomes are known.

- Spec: `docs/specifications/h5_ml_filter.md`, frozen at `18baad8`, with the change-log amendment
  merged in #202 (a feature with no value in a training set is left out of that fit).
- Engine reviewed by Codex before any statistic (PASS at `c2822e6`, merged `1f5f7a8`; amendment
  PASS at `ef5518e`, merged `49e8e05`).
- A first run at `1f5f7a8` stopped on a defect before any aggregate was computed (report SHA-256
  `1c0aa7dc...`); see the spec's change log.
- The development run, at `49e8e05`:
  `python -m semiedge.research.run_h5 develop --data-dir data --output data/reports/h5/develop-49e8e05`.
  Report SHA-256 `c14fe0ee57916a8c1b9438009bab0f334c337dd62e1d67bf7a70e82a25248948`.

## Data and events (D, 2019-2022)

9,415 trigger events: 8,485 scorable, 914 unscorable (a missing minute in the hold), 16
unfillable. By year: 2019 2,052, 2020 2,423, 2021 2,194, 2022 2,746. Features 14 and 15 (the
sector factor) had no value in any 2019 event and were left out of the first fold's fit.

## Walk-forward (out-of-fold, decision cost 10 bps per side)

| Fold | Scorable test events | AUC | Accepted / mean R at 0.50 | at 0.55 | at 0.60 | at 0.65 |
|---|---|---|---|---|---|---|
| 2019 → 2020 | 2,223 | 0.513 | 266 / -0.294 | 128 / -0.371 | 58 / -0.358 | 14 / -0.280 |
| 2019-20 → 2021 | 1,978 | 0.507 | 380 / -0.441 | 213 / -0.468 | 101 / -0.539 | 33 / -0.464 |
| 2019-21 → 2022 | 2,403 | 0.521 | 320 / -0.233 | 152 / -0.149 | 48 / -0.207 | 10 / -0.609 |

Pooled 2020-2022:

| Threshold | Selected | Accepted | Mean R | Mean R at 20 bps |
|---|---|---|---|---|
| 0.50 | 1,088 | 966 | -0.332 | -0.719 |
| 0.55 | 548 | 493 | -0.345 | -0.745 |
| 0.60 | 229 | 207 | -0.411 | -0.821 |
| 0.65 | 62 | 57 | -0.445 | -0.866 |

All 6,604 scorable trigger events (no filter): mean R -0.368, median -1.172, win rate 39.2%. The
accepted events at 0.50: mean -0.332, median -1.131, win rate 41.0%. By year, unfiltered: 2020
-0.350 (40.4% wins), 2021 -0.446 (37.4%), 2022 -0.320 (39.5%).

## What it means

- An AUC of 0.507 to 0.521 is close to a coin flip: the 18 features barely ranked the winners
  above the losers in any year.
- The trigger itself (a 2-sigma 5-minute jump above VWAP, held up to 60 minutes) lost about a
  third of a risk unit per trade after costs. Filtering it with the model removed some losers
  but never turned the selection profitable, and stricter thresholds were worse.
- Permutation importance of the 2022 fold model (descriptive) was at most 0.011 AUC for any
  feature; the largest were the previous session's return (f16) and SMH's and QQQ's 30-minute
  returns (f12, f13).

## Disclosure

One trigger, one feature set, one model setting, four thresholds, as registered. Survivorship
bias (today's 16 stocks) applies. Nothing is changed to rescue it.
