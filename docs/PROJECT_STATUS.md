# Project status

As of 2026-11-29. The live task board is `BOARD.md`; this page is the summary.

**Bottom line:** no trading edge has been found. The platform is partly built: data, risk and the
research tooling work; the automated paper-trading loop does not exist yet.

## Research

- Twelve hypotheses tested so far, none passed: nine strategies FAILED their pre-registered tests,
  two are RETIRED, and lead-lag H1 FAILED (`docs/research/STRATEGY_REGISTRY.md`).
- Lead-lag H1 (`docs/research/LEAD_LAG_RESEARCH_PLAN.md`, #188): on 1-minute bars for 2019-2022,
  0 of 1,632 tests survive the Romano-Wolf correction in the decision version, so Stage C and V do
  not run and V stays unread (`docs/research/LEAD_LAG_RESEARCH_RESULTS.md`). H2 can now only be
  confirmed on forward data; H3 and H4 can still use V if their specs come first.

## Engineering

- Merged in this recovery: #152 (F-179), #158 (F-180), #160, #170, #178, #182 (failed strategies
  kept as research records), #164 (SIM gateway), #163 (same-day execution spec), #166 (SIM mode),
  #176, #157, #167 (SIM state DB), #188 (1-minute data and lead-lag engines), #190 (ADR-019
  accepted), #191 (these reports), the recovery audit (#184), the governance updates #192/#193,
  and board updates.
- Execution loop: see `docs/EXECUTION_READINESS_REPORT.md`.

## Waiting on the owner

Nothing at the moment. Decided 2026-11-29: ADR-019 option B accepted (#190); N1:U16 dropped (F-236).

Governance (owner decisions, 2026-11-29): GitHub no longer requires code-owner review or dismisses
approvals on push. Merges are gated by the required checks and a cross-provider exact-head review;
safety guards and risk ceilings still need the owner under AGENTS.md rule 2.

## Next

Write the H3 and H4 specs before any of their statistics, build the SIM execution loop, then reconciliation, scheduler, alerts and the TrueNAS deployment.
