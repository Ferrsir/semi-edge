# Results: H4b, machine-learning filter for intraday dips held to the next session

**Verdict: FAILED in development.** Both development gates failed:

- **D1:** the pooled out-of-fold AUC was 0.505, below the owner's target of 0.55.
- **D2:** no threshold had 300 accepted events with a mean R above 0.

By the spec's rule, H4b stops before the validation block. V's 1-minute bars (2023-01-03 to
2024-11-12) were not fetched and stay unread.

- Spec: `docs/specifications/h4b_ml_dip.md`, frozen at `96700c4` (#216).
- Engine reviewed by Codex before any statistic. It passed at `2cba48e` after findings F-921 to
  F-923, and was merged as `8307d24` (#217).
- The development run, at `8307d24`:
  `python -m semiedge.research.run_h4b develop --data-dir data --output data/reports/h4b/develop-8307d24`.
  Report SHA-256 `5558237aba4962b1242d44559686687b76a1229ef5cb24295c59975bcd7de7ae`.

## Data and events (D, 2019-2022)

10,317 dip triggers, the same count as the pre-spec feasibility check. Their statuses:

- 6,967 ok;
- 3,323 unscorable, with a missing minute somewhere in the hold, which spans the rest of the
  trigger session and nearly all of the next one;
- 19 unfillable;
- 8 incomplete. These were triggered on 2022-12-30, so their labels need a session after D.

Folds left out 1, 5 and 1 training events whose exit fell in the prediction year. Features 14 and
15 (the sector factor) had no value in 2019 and were left out of the first fold's fit, as the
inherited H5 rule requires.

## Walk-forward (out-of-fold, decision cost 10 bps per side)

| Fold | Scorable test events | AUC | Accepted / mean R at 0.50 | at 0.55 | at 0.60 | at 0.65 |
|---|---|---|---|---|---|---|
| 2019 → 2020 | 1,851 | 0.489 | 344 / -0.297 | 165 / -0.255 | 71 / -0.277 | 14 / -0.116 |
| 2019-20 → 2021 | 1,819 | 0.500 | 432 / -0.483 | 247 / -0.479 | 115 / -0.383 | 43 / -0.188 |
| 2019-21 → 2022 | 1,940 | 0.525 | 290 / -0.270 | 138 / -0.043 | 53 / -0.015 | 16 / +0.096 |

Pooled 2020-2022 (one AUC on all 5,610 scorable events: **0.505**):

| Threshold | Selected | Accepted | Mean R | Mean R at 20 bps |
|---|---|---|---|---|
| 0.50 | 1,427 | 1,066 | -0.365 | -0.763 |
| 0.55 | 723 | 550 | -0.302 | -0.702 |
| 0.60 | 314 | 239 | -0.270 | -0.676 |
| 0.65 | 93 | 73 | -0.112 | -0.498 |

All 5,610 scorable dip triggers, unfiltered: mean R -0.394, median -1.261, win rate 39.9%. By
year: 2020 -0.384 (41.9% wins), 2021 -0.452 (39.0%), 2022 -0.351 (38.8%). The only positive cell
in the table, 16 events at 0.65 in 2022, is too small to mean anything, and the rule required
300 pooled events.

## What it means

- An AUC of 0.49 to 0.53 is a coin flip. The 18 features, including the sector-turn inputs
  (SMH, QQQ and the other 15 stocks' recent returns), did not tell the dips that recover from
  the ones that keep falling.
- The dip trigger itself, held up to the next session's close, lost about 0.4 of a risk unit per
  trade after costs. H5's up-jump trigger, a different setup held for at most 60 minutes, lost
  0.37R. Each frozen setup failed on its own terms. Neither result shows that sharp moves carry
  no information over other horizons or with other rules.
- Permutation importance of the 2022 fold model (descriptive) was at most 0.009 AUC for any
  feature. The largest were SMH's 30-minute return (f12) and the bar's relative volume (f8).
- About a third of the triggers (3,323) were unscorable, because every minute of a hold of
  roughly 1.5 sessions had to be present in the data. They are counted in the trigger and status
  counts and in the Selected column, but they are excluded from every AUC, Accepted count, mean R
  and win rate. Those figures describe scorable events only. The spec fixed this rule before
  the data was read, but that does not show the missingness is unrelated to outcomes, and these
  results say nothing about how the excluded events would have performed.

## Disclosure

One trigger, H5's feature set, H5's model settings, four thresholds and one hold rule, all as
registered. H5's results shaped this design (see the spec). The universe is today's 16 stocks,
so the results are survivorship-biased. Nothing is changed to rescue the test.
