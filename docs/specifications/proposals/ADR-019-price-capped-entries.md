# ADR-019 (ACCEPTED): price-capped entries so a gap cannot breach the risk budget

Status: **ACCEPTED, option B (owner decision, 2026-11-29).** The spec amendment (§3.2, §6.3)
and the code change follow in their own PRs, in the order listed under "What accepting B changes". Findings: F-189 (P1) and F-200 (P2) in `AUDIT_REPORT.md`.

## Problem

The risk manager sizes an entry from the signal close: `qty = budget / (close - stop)`. The entry
fills later, at the next open. If the open gaps up, the real entry-to-stop risk is
`qty * (open - stop)`, which can be far above the budget. Example from the daily engine: 10 shares
sized for a $25 budget fill at $16 against a $9.50 stop, so $65 is at risk.

Two inconsistent answers exist today:

- `docs/specifications/phase2-4-interfaces.md` §3.2 step 3 and §6.3 fill the full approved
  quantity with an at-the-open market order, because such an order cannot be withdrawn after the
  auction. The daily engine (`backtest/engine.py`) does this, so its trades can exceed the budget
  (F-189).
- The newer replays (`intraday.py`, `dip.py`, `intraday_dip.py`, `swing.py`, from #152 and #158)
  cut the quantity after seeing the fill price. That keeps risk inside the budget, but no broker
  order can do it, so those backtests describe trades that could not have been placed (F-200).

## Options

| Option | What is sent | Gap above the cap | Risk inside budget | Executable |
|---|---|---|---|---|
| A. Keep market-on-open, full size (current §3.2/§6.3) | market `opg` for the approved qty | fills, risk can exceed budget | no | yes |
| B. **Limit-on-open at the risk cap** (recommended) | limit `opg` at `stop + budget / qty` (and no higher than the position cap allows) | not filled; the order expires after the auction | yes | yes, if the broker accepts `opg` limit orders |
| C. Market-on-open, then flatten if over budget | market `opg`, then a market sell of the excess | fills, excess sold at the next price | mostly; costs two spreads on the excess | yes |
| D. Keep post-fill resizing in backtests only | as today | resized in the backtest only | yes in the backtest | no: backtest and paper would differ |

## Recommendation: B

Option B is the only one that both keeps the risk inside the budget and is an order a broker can
place. Its cost is missed trades: an entry that gaps above its cap is skipped instead of downsized.
The backtests then model exactly what the paper engine would send.

What accepting B changes:

1. §3.2 step 3: an entry fills at the open only when `open * (1 + slip) <= cap`, with
   `cap = stop + budget / qty`; otherwise it is cancelled with reason `entry_over_risk_cap`.
   Quantities are never changed at the fill.
2. §6.3: entries are limit orders with `time_in_force="opg"` at the cap price. T9 must confirm
   that Alpaca paper accepts `opg` limit orders for the universe (mocked tests plus one documented
   manual paper check) before implementation.
3. Code: the same rule in `engine.py` and the four replays, replacing the post-fill resizing, with
   regressions for gap-up (cancelled), gap-down (filled at full size) and exact-cap cases.
4. Results: every strategy is already FAILED, so no decision depends on a re-run. The replays are
   re-run once under the new rule and both versions are reported, as rule 3 requires.

## Decision

The owner accepted option B on 2026-11-29. Until the follow-up PRs merge, the code behaves as
described under Problem, and no strategy result depends on it (all are FAILED or RETIRED).
