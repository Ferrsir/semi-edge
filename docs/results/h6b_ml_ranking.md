# Results: H6b, daily machine-learning ranking with multi-day holds

**Verdict: FAILED in development** for all three holds. The model's daily top three did not beat
zero, and for the 3- and 5-session holds barely differed from all stocks. The test block
(2023-01-03..2026-11-27) was not used.

- Spec: `docs/specifications/h6b_ml_ranking.md`, frozen at `a8650f0` (#210).
- Engine reviewed by Codex before any statistic (PASS at `aa2b0c7`, merged `e035c3d`).
- Data: H6's (`docs/research/evidence/h6-validation.md`).
- Development run, at `e035c3d`:
  `python -m semiedge.research.run_h6b develop --data-dir data/h6 --output data/reports/h6b/develop-e035c3d`.
  Report SHA-256 `635d5b999b5e614d4c0a9c42407da143f7140feccab4be950d2f4e7a14cb3c29`.

R is the stock's log return minus SPY's over the same days, minus 10 bps per side, divided by the
stock's volatility over the hold. It is a signal-study measure: a positive mean R says the picks
tended to beat the index after costs, but it is not a portfolio return (H6b has no account view by
design).

## Walk-forward

102,060 eligible stock-days in 2016-2022. The means below are on the out-of-fold predictions for
2019-2022: the top-3 picks, and all ok stock-days of those years (60,420 / 60,300 / 60,180 for
the 1 / 3 / 5-session holds).

| Hold | Fold AUC 2019 / 2020 / 2021 / 2022 | Top-3 picks: n, mean R, win rate | All ok stock-days: mean R, win rate |
|---|---|---|---|
| 1 session | 0.509 / 0.523 / 0.511 / 0.491 | 3,021, -0.083, 45.5% | -0.136, 42.3% |
| 3 sessions | 0.506 / 0.499 / 0.504 / 0.509 | 3,015, -0.073, 45.9% | -0.077, 46.0% |
| 5 sessions | 0.482 / 0.511 / 0.496 / 0.495 | 3,009, -0.049, 47.1% | -0.057, 47.4% |

At the stress cost (20 bps per side) the picks' mean R was -0.212, -0.147 and -0.107.

## What it means

- Fold AUCs of 0.482 to 0.523 are weak, near-chance discrimination: the model barely ranked the
  winners above the losers in any fold (no interval was computed, so a small real skill in some
  years is not ruled out).
- Measured against SPY after costs, the mean R of all ok stock-days was negative and smaller the
  longer the hold (-0.136, -0.077, -0.057): costs weigh less over longer holds, as expected. The
  picks' mean R was negative for every hold, so the development gate failed.
- On the owner's question: longer holds reduced the cost drag in this measure, but the model
  found no reliable way to pick stocks that beat the index after costs.

## Disclosure

One model setting, one selection rule, three holds, as registered. Survivorship bias and price
returns only. Nothing is changed to rescue it.
