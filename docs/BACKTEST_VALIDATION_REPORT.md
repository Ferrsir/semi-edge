# Backtest validation report

As of 2026-11-29. What the backtest engines get right, what was wrong and fixed, and what is still
open. Strategy results are in `docs/research/STRATEGY_REGISTRY.md`.

## Engines

| Engine | Used by | On `main` |
|---|---|---|
| `backtest/engine.py` (daily, next-open) | momentum_v1 (retired) | yes |
| `backtest/intraday.py` | intraday_v1 | yes (#152) |
| `backtest/dip.py`, `backtest/intraday_dip.py` | dip_v1, intraday_dip_v1, gap_reversal_v1 | yes (#158) |
| `orb_inplay`, `closing_momentum`, `skill_follow`, `swing` | later strategies | yes (#160, #170, #178, #182) |

## Checks that exist

- Look-ahead: a lookahead clock and per-engine prefix tests (`tests/safety/test_backtest_lookahead.py`,
  `test_signals_never_read_later_bars`).
- Fills: next-bar open plus slippage; an open at or below the stop cancels the entry (ADR-008).
- Risk at the fill: an actual-fill cap in every replay (F-179 #152, F-180 #158, swing tests on #182).
- Data: placeholder bars (the SMCI delisting bars that once produced +363R trades) are masked in
  the dip, intraday_dip, orb_inplay, closing_momentum, skill_follow and swing replays. Two engines
  do not mask them: `intraday_v1`, whose `_grid` keeps zero-volume bars (F-195), and the retired
  daily `backtest/engine.py`; a shared rule now
  lives in `semiedge.data.quality` (PR #188) and new code must use it. Intraday gaps are reported,
  with no trades after a gap.
- Labels on every report: survivorship-biased universe, no earnings blackout, price returns only.

## Defects found in the 2026-11-28/29 recovery and fixed

F-179, F-180 (fills above the risk budget), F-226 (a screen kept trades with missing bars), F-227
(an empty baseline passed a comparison), F-228 (a replication re-selected its variant), F-231 to
F-233 (forward ledger week ends, stop and report). Corrected re-runs: intraday_v1 still fails;
dip_v1's holdout portfolio is +$143 instead of +$181 and still passes its holdout gate
(`docs/recovery/evidence/2026-11-28.md`).

## Open

- F-189 / F-200: how an entry after a gap is sized. ADR-019 option B (limit-on-open at the risk
  cap) was accepted on 2026-11-29 (PR #190); the spec and code changes are still to do.
- F-236: the skill_follow screen's selection changed between two fetches of the same data
  (N1:U16 qualifies on one cache, not on the other). Caches now carry SHA-256 hashes (PR #188) so
  every future run names its exact inputs; N1:U16 was dropped on 2026-11-29 and its holdout is not run.
- #17 walk-forward and sensitivity tooling for the older engines.
