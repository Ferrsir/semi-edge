# Specification: H5, a machine-learning filter for intraday semiconductor signals

Status: **PROPOSED 2026-11-30, before any H5 statistic has been computed and before any bar of the
validation block V has been fetched.** Every rule below is fixed by the commit that merges this
file (ground rule 3). A later change needs a dated change-log entry, a reason, and results under
both versions.

## Why this test exists

On 2026-11-30 the owner asked for "a very refined signal finder for semiconductor / tech stocks"
that does deep research and backtests, uses a neural network or similar model, and then watches
live data for similar signals and filters them into trades. Thirteen hypotheses have failed so
far (`docs/research/STRATEGY_REGISTRY.md`), each a single hand-written rule. H5 tests the other
design: a simple trigger that fires often, and a trained model that decides which of its events
to take. In the literature this is meta-labeling (Lopez de Prado): the model does not pick the
direction, it only filters the trigger's events.

The question H5 answers: on data no test has read, do the events the model accepts make money
after costs, and more than the trigger's events taken without the model?

## Disclosure

- Block D (2019-01-02..2022-12-30) 1-minute bars of the 16 stocks, SMH, SOXX, QQQ and SPY are
  cached and were read by the H1 lead-lag study (descriptive cross-correlations and 1,632
  regressions, `docs/research/LEAD_LAG_RESEARCH_RESULTS.md`). H1 found no tradeable lead-lag. H5
  trains on D; that is its development block.
- Block V (2023-01-03..2024-11-12) 1-minute bars have **not been fetched**. H5 uses V once, as its
  test. After that, V is spent for H3 and H4, which then can be confirmed only on forward data.
- 5-minute and daily bars of 2016-2026 were read by earlier strategies, including an
  opening-range breakout (`orb_inplay_v1`), dip buying and closing momentum. H5's trigger is
  not one of them.
- One trigger, one feature set, one model with fixed settings, one threshold chosen on D by the
  rule below. Every other variant would be a new spec.

## Data

- Alpaca SIP 1-minute bars, split-adjusted, regular session, the 16 stocks of
  `config/universe.yaml` plus SMH, SOXX, QQQ and SPY; the same fetch, manifest and validation as
  the H1 plan (placeholder rule, coverage counts, no forward fill, halt detection). V is fetched
  with the same command and validated the same way before the model is applied.
- 5-minute bars are built from complete 1-minute bars only: a 5-minute bar exists when all five
  of its minutes exist; otherwise it is missing.
- A stock-day is used only if at least 95% of its 1-minute bars exist (the H1 v2 rule).

## Trigger (the primary signal, long only)

At the close of each 5-minute bar from 09:45 to 15:00 (bar ends), for each of the 16 stocks:

- `sigma` = standard deviation of the stock's 5-minute log returns over the prior 20 complete
  sessions (strictly earlier days, at least 15 such sessions, else no event).
- Event when the bar's log return is at least `2 * sigma`, the bar's close is above the session
  VWAP (from 1-minute bars up to that bar), and no event in that stock in the previous 30
  minutes.

## Trade and label (fixed, also used to score the test)

- Entry: the open of the first 1-minute bar after the 5-minute bar ends (one minute of delay is
  not added; the bar after the signal is the fill).
- Risk unit `u = sigma * sqrt(6)` (a 30-minute move) in log-return terms. Stop at entry `* exp(-u)`,
  target at entry `* exp(1.5 u)`, time exit after 60 minutes or at the 15:55 bar, whichever is
  first. Stop and target are checked on 1-minute highs and lows from the entry minute on; if both
  are touched in the same minute, the stop counts. A missing minute ends the trade at the last
  complete minute's close.
- Costs: 10 bps per side (half-spread plus slippage) at the decision cost; 20 bps per side as
  stress. Net return per trade in units of `u` is its R.
- Label for training: 1 if net R at the decision cost is above 0, else 0.

## Features (computed at the bar end, from data up to that bar only)

1-3. The stock's log return over the last 5, 15 and 60 minutes, each divided by `sigma`.
4. Distance of the close from session VWAP, in `sigma`.
5. Distance of the close from the session high and 6. from the session low so far, in `sigma`.
7. Gap: today's open over yesterday's close, log, in units of the stock's 20-day daily return
   standard deviation.
8. Relative volume of the bar: its volume over the median volume of the same bar time in the
   prior 20 sessions.
9. Cumulative volume today over the median cumulative volume to the same time in the prior 20
   sessions.
10. Minutes since the open.
11-12. SMH log return over the last 5 and 30 minutes, in SMH's own `sigma`.
13. QQQ log return over the last 30 minutes, in QQQ's `sigma`.
14-15. Equal-weight return of the other 15 stocks over the last 5 and 30 minutes, in units of
   that average's `sigma`.
16. The stock's previous session return, in its daily standard deviation.
17. Number of earlier events in the same stock today.
18. Number of the 16 stocks with an event in the same bar.

## Model and threshold (development on D)

- Model: scikit-learn `HistGradientBoostingClassifier` with fixed settings: `learning_rate=0.05`,
  `max_iter=200`, `max_leaf_nodes=15`, `min_samples_leaf=200`, `l2_regularization=1.0`,
  `early_stopping=False`, `random_state=20261130`. No hyperparameter search.
- Walk-forward on D: train on 2019 and predict 2020; train on 2019-2020 and predict 2021; train
  on 2019-2021 and predict 2022. The out-of-fold predictions for 2020-2022 choose the threshold:
  from {0.50, 0.55, 0.60, 0.65}, the one with the highest mean net R among accepted events with at
  least 300 accepted events; ties go to the lower threshold. If no threshold has 300 accepted
  events with mean net R above 0, H5 stops here as FAILED in development and V is not fetched.
- The final model is trained on all of D with the chosen threshold, saved, and its file SHA-256,
  the threshold and the out-of-fold report are committed before V's bars are fetched.

## Test on V (once)

The frozen model scores every trigger event in V; events with a score at or above the threshold
are taken. Gates, all required:

- **V1:** at least 100 accepted events.
- **V2:** mean net R of accepted events above 0, with the 90% lower bound of a day-block
  bootstrap (whole V sessions resampled, 10,000 draws, seed 20261130) above 0.
- **V3:** mean net R of accepted events above the mean net R of all trigger events in V (the
  model must add something over the trigger alone).
- **V4:** mean net R of accepted events above 0 at the stress cost.
- **V5:** mean net R of accepted events above 0 after removing the five V sessions with the
  largest accepted-event profit.

Reported whatever the outcome: event and accepted counts, mean and median R, win rate, results by
year, by hour and by stock, the same for all trigger events, the AUC of the model on V, and the
feature importances of the final model (permutation importance on D only).

## If it passes

A pass is still not a strategy. Next, in order, each its own PR: a strategy spec (sizing under
the unchanged `5k` profile, the 15:55 flatten, at most one position per stock), a frozen forward
SIM ledger of 120 sessions that scores live bars with the frozen model through the SIM loop, with
the pass rule fixed before it starts, and paper orders only after that ledger passes and the
owner decides.

## If it fails

Recorded as FAILED with every number above. The trigger, features, model settings and threshold
grid are not changed to rescue it.
