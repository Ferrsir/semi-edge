# Specification: `xtrend_v1` (cross-asset trend)

Status: **Specified 2026-11-30, before any statistic of this rule has been computed, and before
any bar of nine of its eleven symbols has been fetched** (SPY and QQQ: see Disclosure). Every rule, sample, cost and gate below is fixed by the commit that merges this file
(ground rule 3). A later change needs a dated change-log entry, a reason, and results under both
versions.

## Why this test exists

Twelve hypotheses on semiconductor stocks have failed (`docs/research/STRATEGY_REGISTRY.md`). On
2026-11-30 the owner asked for a different strategy family if semiconductor signals keep failing,
and chose cross-asset trend following, with a separate risk profile for allocation strategies to
be drafted for the owner's approval.

Trend following across asset classes (time-series momentum) is the strategy family with the
longest record of independent published evidence. This spec does not claim that record carries
over. It tests one fixed, widely used form of the rule on the data this project can get, with
gates fixed now.

## How it differs from `trend_v1`

`trend_v1` ranked semiconductor and tech stocks weekly, with stop-based exits and the `5k` risk
profile (at most 20% of equity invested). It failed on X60, and earned a fraction of the index
because most of the account sat in cash. `xtrend_v1` holds whole asset classes (stocks, bonds,
gold, commodities, real estate), rebalances monthly, has no stops, and is judged on the strategy's
own return as if fully invested, with the account-level result under the current limits reported
beside it.

## Disclosure

- Of the 11 symbols, only SPY and QQQ have been fetched by this project: their split-adjusted
  daily bars (2016-01-04 onward) are cached and were read as benchmarks and regime filters in
  earlier specs. Their dividend-adjusted (`all`) bars have not been fetched. No bar of IWM, EFA,
  EEM, VNQ, TLT, IEF, GLD, DBC or SHY has been fetched or read. No statistic of this rule has
  been computed on any of them.
- The broad history of these asset classes over 2016-2026 is public knowledge (for example, the
  2020 crash and the 2022 fall in both stocks and bonds). The historical run is therefore not
  out-of-sample in the strict sense, and it is labelled **development evidence**. Confirmation is
  the forward SIM ledger below.
- One rule, one parameter set. No variant is tried. If a second variant is ever run, it is a new
  spec, and both counts go in the registry.

## Data

- **Universe, fixed:** risky assets SPY, QQQ, IWM, EFA, EEM, VNQ, TLT, IEF, GLD, DBC; cash asset
  SHY. No substitution: if a symbol has no bar on a needed session, the whole run stops with an
  error (fail closed), and the spec is amended before any result is read.
- **Bars:** Alpaca SIP daily bars, regular session, `adjustment=all` (splits and dividends), so
  returns include distributions. The fetch writes a manifest with source, feed, adjustment,
  symbols, date range, fetch time, row counts and file SHA-256, like the 1-minute manifests.
- **Validation before any statistic:**
  - Shared placeholder rule (`semiedge.data.quality.placeholder_mask`): any masked bar anywhere
    in the sample, for any of the 11 symbols, stops the run (F-463).
  - Open, high, low and close must all be finite and positive.
  - Coverage first: every session of the XNYS calendar in the sample exists for all 11 symbols,
    counted and reported, with zero NaN after alignment. A comparison that silently drops missing
    rows is not a check.
  - Prices must be finite and positive; any other value stops the run.
  - Dividend adjustment check, with fixed tolerances: GLD pays no distribution, so on every
    session its `all` and `split` closes must agree to a relative difference of at most 1e-6
    (float rounding), counted and reported. For TLT, which pays monthly, the ratio of `all` to
    `split` at the last session divided by the same ratio at the first session must exceed 1.05
    (about 11 years of distributions at a yield of 2% or more give well over 1.2, so 1.05 only
    catches a series the vendor did not adjust). Either failure stops the run.
- **Sample:** 2016-01-04 (first cached session) to 2026-11-27. The rule needs 253 closes, and
  2016 has only 252 sessions from 2016-01-04, so the first decision is the last session of
  January 2017 and the first trade is the first open of February 2017 (corrected before any data,
  F-451). Evaluation runs from that open to the close of 2026-11-27; November 2026 is a partial
  last month and is included as such.

## Rule

On the last session of each calendar month, after the close:

1. For each of the 11 symbols, `R12` = adjusted close today / adjusted close 252 sessions earlier
   − 1.
2. A risky asset is **eligible** when its `R12` is greater than SHY's `R12` (absolute momentum).
3. Rank the eligible assets by `R12`, highest first; ties broken by symbol name.
4. Target: one third of the strategy's capital in each of the top three eligible assets. Each of
   the three slots with no eligible asset goes to SHY.
5. Orders execute at the **next session's open** (market-on-open). Weights are reset to target
   at each rebalance; between rebalances they drift with prices.

Signals use only closes up to and including the decision session; execution uses the next open.
The engine reads bars through the existing lookahead clock (`tests/safety/test_backtest_lookahead.py`
pattern), with a prefix test (a run cut at month m makes the same decisions up to m) and a
future-poisoning test (changing any bar after a decision session leaves that decision unchanged).

## Costs

Per side, on the notional actually traded: half-spread 2 bps plus slippage 3 bps (decision cost,
5 bps per side). Stress cost: 10 bps per side. The portfolio is self-financing: at each
rebalance the post-trade value `v` solves `v + c * sum_s |w_s v - h_s| = V`, where `V` is the
value of the holdings `h_s` at the execution open and `c` the per-side cost, so the cost is
charged on exactly the trades made (F-452). The first purchase is charged once, on the amount
bought. These are assumptions for liquid ETFs, stated as such; the
forward ledger records actual quoted spreads at execution to check them.

## Benchmarks (same data, same execution rule and costs)

- **B1, 60/40:** 60% SPY, 40% IEF, reset monthly.
- **B2, SPY:** buy at the first open of February 2017 (the strategy's first trade), hold.
- **B3, equal weight:** one tenth in each risky asset, reset monthly.
- **Cash:** SHY, held.

## Gates (all from the first open of February 2017 to the close of 2026-11-27, at the decision cost)

- **G1:** compound annual return above SHY's.
- **G2:** Sharpe ratio of monthly returns in excess of SHY at least equal to B1's.
- **G3:** maximum drawdown (month-end equity) no worse than 60% of B2's maximum drawdown.
- **G4:** G1 to G3 still hold at the stress cost.
- **G5:** with the strategy's three best monthly returns set to zero (the months stay in the
  count), compound annual return still above SHY's.

Conventions: monthly returns are month-end to month-end equity, the first month starting from
the value before the first trade; compound annual return is `prod(1 + r) ** (12 / n) - 1` over
the `n` monthly returns; Sharpe is the mean over the standard deviation (ddof 1) of monthly
returns minus SHY's, times `sqrt(12)`; drawdown is measured on month-end equity.

xtrend_v1 **passes development** only if G1 to G5 all hold. Reported whatever the outcome: annual
returns by calendar year, turnover, months in each asset, Sharpe and drawdown of every benchmark,
a 90% percentile interval for the Sharpe difference with B1 from a moving-block bootstrap of
the paired monthly excess returns (block length 6 months, 10,000 resamples, seed 20261130;
descriptive), and the minimum track record length for the observed Sharpe against a Sharpe of 0
at 95% confidence (Bailey and Lopez de Prado, using the skewness and kurtosis of the monthly
excess returns), set against the months available. The report
states plainly that 118 monthly observations (February 2017 to November 2026) cannot distinguish a small Sharpe advantage
from zero.

**Account-level view (reported, not a gate):** the same decisions under the `5k` profile, the
default profile and, if the owner approves one, the allocation risk profile. Sizing: the target
weights are first combined by symbol (two empty slots give one SHY weight of two thirds), then
each symbol, SHY included, is capped at the profile's per-position limit (`5k`: 25%; default:
5%), then the total is capped at the profile's gross limit (`5k`: 75%; default: 20%) by scaling
all weights down equally. Whatever is not invested stays as uninvested cash earning nothing.

## If it passes: forward SIM ledger

A pass is development evidence only. The confirmation is a frozen forward SIM ledger:

- Frozen version: the engine commit that produced the passing run.
- Starts at the first month-end decision after the result is merged. It runs for exactly 12
  holding periods: from the first execution open to the close of the last session of the twelfth
  calendar month after the first decision. No early stop, except that a data failure under the
  fail-closed rules above pauses the ledger and the owner decides whether it resumes; a paused
  ledger cannot pass.
- Every decision is triggered by a scheduled job created in the same PR that starts the ledger
  (not a reminder in a log), and records the decision, quoted spreads and SIM fills.
- Quotes: for each order, the last SIP NBBO quote at or before the execution open and no older
  than 2 seconds, with bid > 0 and ask > bid. A missing or invalid quote is recorded as missing
  and left out of the median. More than 10% of orders with missing quotes fails the spread check.
- Pass rule, fixed now: total return over the 12 holding periods above SHY's over the same
  span, and median quoted half-spread over all orders with a valid quote no worse than 2 bps.
- Twelve months cannot confirm a Sharpe advantage statistically; the ledger confirms that the
  rule runs as specified, costs what was assumed, and does not lose against cash. Paper orders
  then need the allocation risk profile and the owner's decision.

## Change log

- 2026-11-30, before any data, after the independent review of rules and engine (Codex FAIL at
  `17a60c5`, F-451..F-458): first decision moved to the end of January 2017 (F-451), self-financing costs
  (F-452), finite-price checks and fixed adjustment tolerances (F-453, F-454), metric, bootstrap
  and track-record conventions (F-455), forward ledger endpoint, quotes and pause rule (F-456),
  precise disclosure and account view (F-457), SHY treatment and drift in the allocation-profile
  proposal (F-458). No result exists under either version.
- 2026-11-30, before any data, after the re-review (Codex FAIL at `b83ea2e`, F-459..F-464):
  every evaluation date now starts at the first open of February 2017 with 118 monthly
  observations (F-459); account-view sizing by symbol after aggregation (F-460); all four prices
  validated (F-461); non-finite weights rejected (F-462); placeholder bars rejected anywhere in
  the sample (F-463); status line and this log (F-464). No result exists under any version.

## If it fails

It is recorded as FAILED in the registry with every number above. No parameter (lookback, number
of holdings, universe, rebalance day) is changed to rescue it.
