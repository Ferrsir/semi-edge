# Project status

As of 2026-11-29. The live task board is `BOARD.md`; this page is the summary.

**Bottom line:** no trading edge has been found. The platform is partly built: data, risk and the
research tooling work; the automated paper-trading loop does not exist yet.

## Research

- Eleven strategies tested, all failed (`docs/research/STRATEGY_REGISTRY.md`).
- Lead-lag program (`docs/research/LEAD_LAG_RESEARCH_PLAN.md`, PR #188): 1-minute data for
  2019-2022 fetched and validated; Stage A (descriptive) done; Stage B (1,632 tests with
  Romano-Wolf correction) running on the discovery block after an independent engine review.
  Results: `docs/research/LEAD_LAG_RESEARCH_RESULTS.md`.

## Engineering

- Merged in this recovery: #152 (F-179), #158 (F-180), #166 (SIM mode), #176, #157, the recovery
  audit (#184) and board updates.
- In review: #164 (SIM gateway, Codex PASS, owner approval), #160/#170/#178/#182 (failed
  strategies as research records, Codex PASS, owner approval in order), #188 (1-minute data and
  lead-lag engines), #163 (same-day execution spec, F-188 open), #167 (SIM DB), #190 (ADR-019).
- Execution loop: see `docs/EXECUTION_READINESS_REPORT.md`.

## Waiting on the owner

1. Approve #160, #170, #178, #182 (in order) and #164.
2. Decide N1:U16 (F-236): pre-register and test once, forward-test only, or drop.
3. Decide ADR-019 (PR #190).

## Next

Finish the lead-lag program (Stage B, then C and V if anything passes), build the SIM execution
loop, then reconciliation, scheduler, alerts and the TrueNAS deployment.
