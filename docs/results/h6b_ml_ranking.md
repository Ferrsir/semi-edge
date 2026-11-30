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

R is the stock's return minus SPY's over the same days, minus 10 bps per side, in units of the
stock's volatility over the hold. A positive mean R means beating the index after costs.

## Walk-forward (2016-2022, 102,060 eligible stock-days)

| Hold | Fold AUC 2019 / 2020 / 2021 / 2022 | Top-3 picks: n, mean R, win rate | All ok stock-days: mean R, win rate |
|---|---|---|---|
| 1 session | 0.509 / 0.523 / 0.511 / 0.492 | 3,021, -0.083, 45.5% | -0.136, 42.3% |
| 3 sessions | 0.506 / 0.499 / 0.505 / 0.510 | 3,015, -0.073, 45.9% | -0.077, 46.0% |
| 5 sessions | 0.482 / 0.511 / 0.496 / 0.495 | 3,009, -0.049, 47.1% | -0.057, 47.4% |

At the stress cost (20 bps per side) the picks' mean R was -0.212, -0.147 and -0.107.

## What it means

- An AUC of 0.48 to 0.52 means the model could not rank tomorrow's (or next week's) winners above
  the losers in any year.
- Against SPY after costs, the average stock-day of these 60 large caps lost a little, and less
  the longer the hold (-0.136, -0.077, -0.057): costs weigh less over longer holds, as expected,
  but no hold beat the index.
- On the owner's question: holding for days does reduce the cost drag, but with no signal to
  pick the stocks, it does not create a margin over simply holding the index.

## Disclosure

One model setting, one selection rule, three holds, as registered. Survivorship bias and price
returns only. Nothing is changed to rescue it.
