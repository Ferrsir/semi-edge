# Proposal: an `allocation` risk profile for monthly ETF strategies

Status: **PROPOSED, needs the owner's decision.** Nothing here changes code, config or ceilings
until the owner approves it. Raising a ceiling in `src/semiedge/safety/limits.py` is the owner's
decision alone (AGENTS.md rule 2).

## Why

On 2026-11-30 the owner chose to allow allocation strategies under a separate, owner-approved
risk profile, and to test cross-asset trend (`docs/specifications/xtrend_v1.md`). The current
profiles were written for stop-based stock trading and cannot run that rule:

| Limit | `risk.yaml` | `risk_5k.yaml` | Ceiling (`limits.py`) | What `xtrend_v1` needs |
|---|---|---|---|---|
| Max position | 5% | 25% | 25% | about 33% (three equal slots, plus drift) |
| Max gross exposure | 20% | 75% | 75% | 100% (every slot filled, cash slots in SHY) |
| Max positions | 4 | 3 | 4 | 3 risky + SHY |
| Risk per trade (entry to stop) | 0.25% | 1% | 1% | not defined: the rule has no stops |
| Daily loss halt | 1% | 1% | 1% | a 1% daily move in a stock or bond ETF is routine |
| Drawdown halt | 5% | 5% | 5% | a 5% drawdown happens most years in a 60/40 portfolio |

## Proposal

A third profile, `config/risk_allocation.yaml`, used only by allocation strategies that the owner
has approved by name, with its own ceilings in `limits.py` that the stock profiles cannot use:

- Long only, no leverage, no short selling, no options, no extended hours (unchanged).
- Instruments: only the 11 ETFs named in `xtrend_v1.md`.
- Max position 35% of equity for each risky ETF, checked at each rebalance; between
  rebalances prices may drift a holding above it, and the next rebalance resets it. SHY is the
  cash asset and may hold up to 100% (empty slots, and the drawdown halt below). Max gross
  exposure 100%; max positions 4 (SHY counts).
- No per-trade stop risk; instead a **portfolio drawdown halt at 20%** from the peak month-end
  equity: on a breach, move everything to SHY at the next open and halt until the owner resets.
- No daily loss halt for this profile (it trades once a month); the daily reconciliation still
  runs and alerts on any unexpected position or order.
- Rebalances only on the scheduled month-end decision; any other order is refused.

## What the owner would approve

1. The numbers above, or different ones.
2. That they apply only to strategies the owner names (initially `xtrend_v1`, and only after its
   forward SIM ledger passes).

If approved, the lead opens one PR with the new ceilings, the profile file and tests showing the
stock profiles cannot load the new ceilings. Until then, `xtrend_v1` is researched and run in SIM
only, which needs no profile change.
