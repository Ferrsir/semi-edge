# Lead-lag research results

Results of the program pre-registered in `docs/research/LEAD_LAG_RESEARCH_PLAN.md`, in the order
the plan runs them. Every statement says whether it is a verified result, a descriptive look, or
an open item. Nothing here is a trading signal.

## Data (step 3)

- 1-minute Alpaca SIP split-adjusted bars, block D 2019-01-02..2022-12-30, 1,008 sessions, the
  16 stocks plus SMH, SOXX, QQQ and SPY. Fetch manifest with per-file SHA-256:
  `data/raw/bars/1min/manifests/fetch-discovery-2019-2022-split.json` (local, git-ignored); the
  hashes are repeated in the committed validation report.
- Validation report, committed before any statistic:
  `docs/research/evidence/minute-validation-discovery.md` (`066ec21`). The liquid names are almost
  complete (NVDA misses 64 of 391,860 minutes). Thinly traded names lack many minutes because no
  trade printed in them: SMCI 56% (it was not listed on Nasdaq until January 2020), VRT 33% (it
  did not exist as VRT before February 2020), ASML 28%, SNPS 21%, ANET 11%, CDNS 7%, KLAC 4%.
- Quote availability: SIP NBBO quotes exist for block D (`docs/research/evidence/quote-availability.md`).

## Stage A: structure (descriptive; selects nothing)

Command: `python -m semiedge.research.run_stage_a --data-dir data --output data/reports/leadlag/stage_a-87b5882`
(engine at `87b5882`, 12m54s). Both completeness versions were run, as the plan requires.

### Coverage

Definition 4 needs 15 complete sessions in the previous 20 before a day's residual exists. The
pair sector factor needs 10 of the 14 other stocks to trade in a minute. In 2019 SMCI and VRT
have no bars at all and ASML and SNPS miss many minutes, so the factor is often undefined and the
session counts as incomplete, even for two liquid stocks.

| Version | Relations with any scored day | With at least 300 days | With at least 500 days |
|---|---|---|---|
| v1 (session complete at 100% of minutes) | 7 of 272 | 7 | 0 |
| v2 (95%, the decision version) | 96 of 272 | 59 | 8 |

NVDA->AMD, for example, is scored on 1 day under v1 and 409 days under v2. The SMH-leader
relations, whose residuals need only QQQ, reach 936 days. Relations scored on a single day show
zero-width intervals in the raw report and say nothing.

The definitions were not changed after seeing this. Stage B runs as registered; relations without
enough data fail its 500-row and 5% unscorable gates, and those failures are a data limitation,
not evidence either way.

### What the well-covered relations show (v2, the 59 relations with at least 300 days)

- Residual returns move together within the minute: contemporaneous correlations of 0.39
  (NVDA, AMD), 0.45 (SMH, LRCX), 0.36 (SMH, AVGO), 0.22 (MU, INTC).
- One minute later the correlation is gone. No relation has a lag-1 cross-correlation whose 95%
  interval lies above zero. 24 of the 59 have an interval below zero (a small next-minute
  reversal); the rest include zero. The largest positive lag-1 values are +0.009 (MU->INTC,
  interval -0.007..+0.026) and +0.006 (NVDA->AMD, -0.004..+0.015).
- At lags of 2 to 10 minutes the correlations stay within about +-0.01.

This is a descriptive look. The formal test is Stage B, which controls for the follower's own
recent move, QQQ, the sector and the time of day, and corrects for 1,632 tests.

## Stage B: predictive test

**Result: no test passes. H1 is a null result and is FAILED** (plan, "Selection and Stage V").
Stage C and Stage V do not run, and V's bars are not fetched.

Runs on block D (2019-2022), engine reviewed by Codex before the run (PASS at `1c4784b`):

| Version | Command (commit) | Report SHA-256 | Fitted | Romano-Wolf rejected | Pass walk-forward |
|---|---|---|---|---|---|
| v1, every session complete | `python -m semiedge.research.run_stage_b --data-dir data --output data/reports/leadlag/stage_b-fa0e37b` (`fa0e37b`) | `3ddee251...` | 48 of 1,632 | 4 | 3 (all SMH->AMAT) |
| **v2, 95% complete (decides)** | `python -m semiedge.research.run_stage_b --data-dir data --output data/reports/leadlag/stage_b-213de7e-v2 --version v2` (`213de7e`) | `c24901be...` | 399 of 1,632 | **0** | **0** |

`213de7e` only adds the `--version` switch to run v2 alone (the first attempt to run both versions
together was stopped by low memory after v1 finished); it changes no statistic.

- Tests that could not be fitted fail by the plan's rules, not by choice: in v2, 564 have fewer
  than 500 scorable observations and 669 have more than 5% of their signals unscorable.
- The largest v2 statistics are all AMAT following SMH or the sector factor (t = 4.55 for
  SMH->AMAT k=1 h=30), and none clears the family-wise 5% bar across the 399 fitted tests.
- The size, read as description only: in the strongest test, one standard deviation of the
  leader's signal predicts about 0.4 bps of AMAT residual return (about 1 bps at the z >= 3 event
  threshold Stage C would use), against a round trip of about 20 bps with the assumed costs. Even
  a test that cleared the statistical bar would have been far below the cost of trading it.
- v1 rejected 4 of its 48 fitted tests because a smaller family has a lower bar. It is not the
  decision version, and the same relation does not survive in v2.

Per the plan, this result does not lead to widened thresholds, added horizons, other factor
definitions or another bar size on D or V.
