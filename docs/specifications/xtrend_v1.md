# Specification: `xtrend_v1` (cross-asset trend)

Status: **Specified 2026-11-30, before any data for its universe has been fetched for this
project.** Every rule, sample, cost and gate below is fixed by the commit that merges this file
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

- No bar of any ETF in the universe below has been fetched or read by this project. SPY and QQQ
  daily bars are in the cache (2016-01-04 onward) and have been used as benchmarks and regime
  filters in earlier specs; their history as such is not a result of this rule.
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
  - Shared placeholder rule (`semiedge.data.quality.placeholder_mask`); any masked bar on a
    decision or execution session stops the run.
  - Coverage first: every session of the XNYS calendar in the sample exists for all 11 symbols,
    counted and reported, with zero NaN after alignment. A comparison that silently drops missing
    rows is not a check.
  - Dividend adjustment check: GLD pays no distribution, so its `all` and `split` closes must agree
    on every session (counted, reported). For TLT, the `all` series must rise relative to the
    `split` series over the sample (bond ETFs pay monthly); a flat ratio means the vendor did not
    adjust, and the run stops.
- **Sample:** 2016-01-04 (first cached session) to 2026-11-27. The 12-month lookback means the
  first decision is the last session of December 2016 and the first trade is the first session of
  January 2017. Evaluation runs January 2017 to November 2026.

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

Per side, on traded notional: half-spread 2 bps plus slippage 3 bps (decision cost, 5 bps per
side). Stress cost: 10 bps per side. These are assumptions for liquid ETFs, stated as such; the
forward ledger records actual quoted spreads at execution to check them.

## Benchmarks (same data, same execution rule and costs)

- **B1, 60/40:** 60% SPY, 40% IEF, reset monthly.
- **B2, SPY:** buy at the first open in January 2017, hold.
- **B3, equal weight:** one tenth in each risky asset, reset monthly.
- **Cash:** SHY, held.

## Gates (all on January 2017 to November 2026, at the decision cost)

- **G1:** compound annual return above SHY's.
- **G2:** Sharpe ratio of monthly returns in excess of SHY at least equal to B1's.
- **G3:** maximum drawdown (month-end equity) no worse than 60% of B2's maximum drawdown.
- **G4:** G1 to G3 still hold at the stress cost.
- **G5:** after removing the strategy's three best months, compound annual return still above
  SHY's.

xtrend_v1 **passes development** only if G1 to G5 all hold. Reported whatever the outcome: annual
returns by calendar year, turnover, months in each asset, Sharpe and drawdown of every benchmark,
a day-block bootstrap 90% interval for the Sharpe difference with B1 (descriptive), and the
minimum track record length for the observed Sharpe against the record available. The report
states plainly that about 119 monthly observations cannot distinguish a small Sharpe advantage
from zero.

**Account-level view (reported, not a gate):** the same run scaled to the current `5k` limits
(20% gross exposure) and, separately, to the allocation risk profile if the owner approves one.

## If it passes: forward SIM ledger

A pass is development evidence only. The confirmation is a frozen forward SIM ledger:

- Frozen version: the engine commit that produced the passing run.
- Starts with the first month-end after the result is merged; runs for **12 monthly
  rebalances**, no early stop except a safety halt.
- Every rebalance is triggered by a scheduled job created in the same PR that starts the ledger
  (not a reminder in a log), and records the decision, quoted spreads and SIM fills.
- Pass rule, fixed now: forward return above SHY's over the 12 months, and median quoted
  half-spread at execution no worse than 2 bps.
- Twelve months cannot confirm a Sharpe advantage statistically; the ledger confirms that the
  rule runs as specified, costs what was assumed, and does not lose against cash. Paper orders
  then need the allocation risk profile and the owner's decision.

## If it fails

It is recorded as FAILED in the registry with every number above. No parameter (lookback, number
of holdings, universe, rebalance day) is changed to rescue it.
