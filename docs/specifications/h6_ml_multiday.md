# Specification: H6, a machine-learning filter for multi-day holds on unseen stocks

Status: **PROPOSED 2026-11-30, before any bar of its universe has been fetched and before any H6
statistic.** Every rule below is fixed by the commit that merges this file (ground rule 3). A
later change needs a dated change-log entry, a reason, and results under both versions.

## Why this test exists

On 2026-11-30 the owner asked whether holding for a few days could earn a larger margin than day
trading, and asked for it to be tested. Costs argue that it can: a round trip costs about 0.2%,
which is about a fifth of a typical 60-minute move in these stocks but about 3% of a typical
5-day move. H6 asks the H5 question over days instead of minutes: a simple daily trigger fires
often, a trained model decides which events to take, and each accepted trade is held for a fixed
number of sessions. The holding periods are fixed here, not chosen from results.

## Disclosure

- **Universe: 60 US large caps this project has never fetched or read**, chosen 2026-11-30 from
  industrials, materials, consumer, health care, utilities, real estate and energy, excluding
  every symbol in U80, X60, Y60, the H1/H5 universe, the `xtrend_v1` ETFs and every cached file
  (213 symbols checked). The list (U60H) is fixed below. Every symbol has traded under the same
  ticker since before 2016 to the author's knowledge; the fetch is the check, and a symbol
  without bars on a needed session follows the missing-data rules below, it is never replaced.
- The universe is today's survivors, so results are survivorship-biased.
- SPY daily bars (2016-2026, split-adjusted) have been read by earlier tests; H6 uses SPY only as
  the market benchmark in its return measure.
- Earlier daily strategies on other stocks (`swing_v1`, `trend_v1`, `dip_v1`) failed. H6's
  trigger is not one of their rules, and none of their data is used.
- The owner's question ("does holding longer pay more?") is answered by reporting all three
  holds, with a family-wise correction across them.

U60H: MMM EMR ETN ITW PH ROK DOV CMI PCAR NSC CSX UNP WM RSG GD NOC TRV SHW ECL APD NUE FCX NEM
VMC MLM CL KMB GIS HSY MDLZ STZ CLX SYY KR DG ROST TJX ORLY AZO YUM CMG MAR BDX SYK MDT BSX ZBH CI
HUM CVS MCK AEP EXC XEL SRE ED PSA O EOG VLO.

## Data

- Alpaca SIP daily bars, split-adjusted (`adjustment=split`), 2015-01-02..2026-11-27, for U60H
  and SPY, fetched into a data directory of their own so no existing cache changes. The fetch
  writes a manifest (source, feed, adjustment, symbol, range, fetch time, rows, file SHA-256).
- Validation, committed before any statistic: XNYS sessions from `TradingCalendar`; for each
  symbol, missing sessions, placeholder bars (`semiedge.data.quality.placeholder_mask`, treated
  as missing), duplicate dates, non-finite or non-positive prices, high below low, open or close
  outside the range, all counted per symbol.
- A missing session is missing: nothing is forward-filled. Dividends are not in split-adjusted
  bars; returns are price returns, stated as such in every report.
- **Blocks.** D: 2016-01-04..2022-12-30 (development; 2015 is warm-up history only).
  V: 2023-01-03..2026-11-27 (the one test).

## Daily quantities (session `d`, all from bars of sessions up to `d`)

- `C_d`, `O_d`, `H_d`, `L_d`, `V_d`: the session's close, open, high, low and volume.
- Daily log return `r_d = ln(C_d / C_{d-1})` when both closes exist.
- `s_d`: sample standard deviation (ddof 1) of `r_j` for the 60 sessions `d-59..d` when all 61
  closes exist; else undefined. (It includes session `d`, which is known at the close of `d`.)
- `A_n(d)`: the mean of `C` over sessions `d-n+1..d` when all `n` closes exist.
- `MV_d`: the median of `V` over sessions `d-20..d-1` when at least 15 exist and the median is
  above 0.

## Trigger (long only, decided at the close of `d`)

All of: `r_d >= 2 * s_{d-1}` (a two-sigma up day against the previous 60-day scale);
`C_d > A_50(d)`; `V_d >= 1.5 * MV_d`; and no trigger in the same stock in sessions `d-4..d-1`.
A trigger exists or not from data up to the close of `d` only; later missing bars never remove
it, they only make its outcome unscorable (counted).

## Trades, outcomes and R

For each trigger and each hold `h` in {1, 3, 5} sessions, scored as three separate outcomes:

- Entry at the open of session `d+1`, `P = O_{d+1}`; unfillable if that bar is missing.
- Exit at the close of session `d+h`, `X = C_{d+h}`; unscorable if any bar from `d+1` to `d+h` is
  missing. No stop and no target: a time exit only (stated limitation: no protection inside the
  hold).
- Market-adjusted, cost-adjusted R: `R_h = (ln(X / P) - ln(SPY_X / SPY_P) - 2c) / (s_d * sqrt(h))`,
  with SPY's open of `d+1` and close of `d+h`; `c` = 10 bps per side (decision cost), 20 bps per
  side (stress). The SPY term removes the market's move, so a positive R means beating the
  index over the same days, not just riding it.
- Label for hold `h`: `y_h = 1` if `R_h` at the decision cost is above 0, else 0.
- Every trigger is scored independently; overlapping holds are allowed and never interact.

## Features (at the close of `d`; NaN when an input is undefined)

1. `r_d / s_{d-1}`
2. `ln(C_d / C_{d-5}) / (s_d * sqrt(5))`
3. `ln(C_d / C_{d-20}) / (s_d * sqrt(20))`
4. `ln(C_d / C_{d-60}) / (s_d * sqrt(60))`
5. `ln(C_d / A_20(d)) / s_d`
6. `ln(C_d / A_50(d)) / s_d`
7. `ln(C_d / A_200(d)) / s_d`
8. `ln(C_d / max(H_{d-251..d})) / s_d` (all 252 highs required)
9. `V_d / MV_d`
10. `ln(O_d / C_{d-1}) / s_{d-1}` (the gap into the trigger day)
11. `(C_d - L_d) / (H_d - L_d)` (where the close sits in the day's range; NaN if `H_d = L_d`)
12. SPY `r_d` over SPY's `s_d`
13. SPY `ln(C_d / C_{d-20})` over SPY's `s_d * sqrt(20)`
14. SPY `ln(C_d / A_200(d))` over SPY's `s_d`
15. Number of U60H stocks with a trigger on `d`.
16. Weekday of `d` (0 = Monday .. 4 = Friday).

Every multi-session window requires every bar in it. Features enter the model as float64 in this
order; NaN is passed through; a feature with no finite value in a training set is passed as 0 for
that fit (as in H5's change log).

## Model, development and freeze (one model per hold)

- The model, its fixed settings, the failure rules for small or single-class training sets, the
  scoring column and the NaN handling are those of H5 (`docs/specifications/h5_ml_filter.md`,
  "Model"), with the same pinned scikit-learn.
- For each hold separately: walk-forward on D, train on 2016-2018 and predict 2019; train on
  2016-2019 and predict 2020; 2016-2020 and 2021; 2016-2021 and 2022. A training event's label
  must be known before the prediction year starts: events whose exit session falls in the
  prediction year are left out of that fit.
- Threshold per hold from {0.50, 0.55, 0.60, 0.65} on the pooled out-of-fold predictions for
  2019-2022: the highest pooled mean `R_h` among thresholds with at least 300 accepted scorable
  events; ties go lower; if that mean is not above 0, that hold is FAILED in development. If all
  three holds fail, H6 is FAILED in development and no V statistic is computed. (V's bars come
  in the same fetch as D's, so they exist; they are not used.)
- Development report: for every hold, fold and threshold, events, selected, accepted,
  unfillable, unscorable, mean and median `R_h` and win rate at both costs, fold AUC, and the
  permutation importance of the 2022-fold model (as H5).
- Freeze before any V statistic: one committed record with the engine commit, `uv.lock` hash,
  feature list, data manifest hashes, development report hash, the three final models' hashes
  (each trained on all scorable D events of its hold) and thresholds. The V run verifies the
  record and the engine identity before reading any V bar, rebuilds each model from D and matches
  its hash, and scores every V trigger before any V outcome is computed.

## Test on V (once; per hold that passed development)

Selected events: V triggers with score at or above that hold's threshold. Accepted: selected and
scorable. All means are event-weighted pooled means at the decision cost unless named.

- **W1:** at least 100 accepted events.
- **W2:** mean `R_h` above 0, and its one-sided lower bound above 0: resample all V sessions
  with replacement (N draws of N, zero-event sessions included, one common draw for all stocks),
  pooled mean per draw (0 if no event), 10,000 draws, `numpy.random.default_rng(20261130)`, and
  the `100 * 0.10 / 3` percentile (Bonferroni over the three holds), linear interpolation.
- **W3:** mean `R_h` of accepted events above the mean of all scorable V triggers.
- **W4:** mean `R_h` at the stress cost above 0.
- **W5:** remove the five V sessions with the largest sums of accepted `R_h` (every V session
  ranked, zero sums included, ties to the earlier date); the remaining pooled mean is above 0.
- **W6:** at most 5% of all V triggers, and at most 5% of selected ones, are unfillable or
  unscorable for that hold.

H6 passes for a hold that meets W1 to W6. Reported whatever the outcome, for every hold: counts,
gate values, the lower bound, mean and median R and win rate at both costs for accepted and all
events, by year, by stock and by weekday, V AUC, and the commands and hashes of every input.

## If it passes

A pass is not a strategy. Next, each in its own PR: a strategy spec under the unchanged `5k`
profile (position sizing, at most one position per stock, overnight risk stated), a frozen
forward SIM ledger of 120 sessions with its pass rule fixed first, and paper orders only after
it passes and the owner decides. Live trading stays prohibited.

## If it fails

Recorded as FAILED with every number above. Trigger, features, holds, model settings and the
threshold grid are not changed to rescue it.
