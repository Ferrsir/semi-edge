# Independent code review and progress report

Date: 2026-12-03. Auditor: Codex. Issue: [#227](https://github.com/Ferrsir/semi-edge/issues/227).
Reviewed source: `c6a950bc0939fc61631335a538c3586f81ba26a7` (`main`, PEAD engine #224).
Subsequent board-only merge #228 does not change the reviewed code.

**The research foundation is substantial, but SEMI-EDGE cannot yet run an unattended,
restart-safe SIM or paper trading cycle.** Current main has one reproduced, previously known
P1 backtest issue and two newly reproduced P2 defects. Corrections for the new defects are
tracked in [#229](https://github.com/Ferrsir/semi-edge/issues/229). Cross-provider review of
the corrections is separate from this audit.

## Evidence and scope

Verified here: fresh GitHub issue/PR discovery through the Ferrisfy connection; fetch of main;
inventory of 108 tracked files under `src/semiedge`; the complete offline test suite with the
locked dashboard and research dependencies; repository-wide lint, formatting, types, medium/high
severity static security checks, dependency advisory checks, and unsafe-configuration checks.
Manual inspection concentrated on safety/configuration, risk admission, broker/SIM fills,
state transitions/recovery, data provenance, backtest fills, research input guards/gates,
dashboard truthfulness, and governance workflow boundaries.

This is a repository-wide review with targeted manual inspection, not a claim that every line
has been proved correct. Passing tests do not establish execution readiness, profitability,
or production operation. No actual broker/vendor data request, credential read, historical
market-data backtest, research holdout run, or order was performed in this audit. Public package
advisory queries and GitHub operations were the only external checks.

Previously recorded research outcomes below are **reported**, from the committed registry and
result documents; they were not rerun. The foundation checkout's uncommitted snapshot and other
agents' worktrees were preserved.

## Findings, ordered by impact

### F-189: daily fills can exceed the approved risk budget (P1, existing, still open)

`src/semiedge/backtest/engine.py`, `_Simulation.open_session`, fills `approved_shares` at the
slipped next open. It checks available cash but does not cap the entry price by the original
entry-to-stop risk budget. A hand-built fixture reproduced 10 shares filled at 16.00 with a
9.50 stop: entry-to-stop risk 65.00 against a 25.00 admission budget. These are synthetic
arithmetic results, not market performance.

Reproduce from this worktree in PowerShell:

```powershell
$env:PYTHONPATH='tests'
@'
from backtest_fixtures import scenario
from semiedge.backtest.engine import run_backtest
request, data, gate, cal = scenario.__wrapped__()([(16, 16.5, 15.5, 16, 100)])
result = run_backtest(request, data, gate=gate, calendar=cal)
t, = result.trades
print(dict(shares=t.shares, entry=t.entry_price, stop=t.stop,
           risk=t.shares*(t.entry_price-t.stop),
           budget=request.settings.initial_equity*request.risk.max_risk_per_trade_pct))
'@ | .venv/Scripts/python.exe -
```

ADR-019 accepts limit-on-open entries, but explicitly leaves the shared contract amendment and
legacy engine/replay changes to follow-up PRs, after the stated paper-OPG verification prerequisite.
The SIM gateway gained that entry type in #219; the daily engine still has this issue. The
post-fill resizing in newer replays remains the separate, documented F-200 model/execution
parity issue. Neither should be hidden by reporting the gateway work as end-to-end completion.

### F-1116: malformed pending-order classification can bypass reservations (P2, new)

`src/semiedge/risk/manager.py`, `_input_problems`, checks pending price and quantity but accepts
unknown `side` and non-boolean `is_entry`. `_Batch.buy_notional` ignores a side it does not
recognize as BUY; position-slot accounting uses the unchecked entry flag. These shared frozen
dataclasses intentionally do not validate in their constructors, so the manager is the required
validation boundary.

Synthetic reproduction: on 100,000 equity/cash, a pending 1,000-share order priced at 100 blocks
a 50-share new proposal when its side is `OrderSide.BUY`. The identical pending record with
side `None` or `"BUY"` allows all 50 shares. Correction #229 rejects invalid side/flag types with
`invalid_input` before sizing, preserving valid BUY/SELL behavior and all risk ceilings.

### F-1117: staged or insufficient protective orders appear armed (P2, new)

`src/semiedge/dashboard/desk.py`, `collect_desk`, treats any nonterminal protection row for an
open symbol as an armed stop. `staged` explicitly means never sent. `unknown` and `submitting`
also establish no confirmed protection. A staged synthetic row produced `stops_armed=1` and
`protected=True`. A row can also cover too few remaining shares, belong to an earlier entry in
the same symbol, or retain an obsolete lower stop.

Correction #229 counts a position as protected only when broker-confirmed accepted/partially
filled protective sells for its current entry cover its entire remaining quantity at a stop
at least as high as the recorded stop. Missing confirmation and mismatched coverage remain
unprotected. This display describes persisted confirmation; it does not contact a broker or
replace reconciliation.

The new regression selection on unchanged source produced **22 failures and 6 passing
controls**. The full risk/desk/dashboard selection after correction passed **188 tests**.
The exact tests and validation are in the #229 branch and its audit-log entry.

## Current engineering progress

| Area | Current state | Remaining work or qualification |
|---|---|---|
| Configuration and paper safety | Implemented; offline safety checks pass | No live endpoint path is authorized. Actual paper order integration remains absent. |
| Daily/intraday data | Schemas, completion calendar, provenance-separated caches, ingestion and split handling implemented | Vendor availability, coverage and corporate-action integration are separate from fixture correctness. #18 remains open. |
| Indicators and scanner | Implemented with prefix/look-ahead tests | The original momentum rule is retired research, not a validated edge. |
| Risk admission | Independent R01–R17 manager, sizing, earnings and halt checks implemented | F-1116 correction awaits review. Admission cannot alone enforce fill-time risk or protection. |
| Backtests and metrics | Multiple engines, costs, benchmarks and metrics implemented | F-189/F-200 remain; standalone walk-forward/sensitivity delivery #17 remains open. |
| SIM gateway | In-memory fills, order IDs, OCO behavior, cash settlement and limit-on-open buys implemented | Gateway state is not a durable bot. It has no restart restore path by itself. |
| State store | SQLite writer lock, transactions, order-state machine, fill deduplication, halt records and read-only interface implemented | Persistence primitives do not implement broker reconciliation or restore an in-memory SIM gateway. |
| Order/position management | Contracts and SIM primitives exist | Persistent OrderManager, restart orchestration, position exits and trading loop are still missing (#21/#22/#23/#213). |
| Scheduler and operations | Not implemented as a trading service | Exchange-close scheduling/heartbeat #24, notifier #26, deployment/shutdown #27 still pending. No unattended bot demonstrated. |
| Dashboard | Cache/synthetic/SIM views and charts implemented | F-1117 correction awaits review. A SIM source selector is not evidence of a running SIM engine. |
| Security | Redaction/inert text boundaries and extensive safety tests implemented | Full consumer-to-persistence/display/notifier acceptance scenario #29 remains open. |
| Governance | Required CI workflow structure and board-only PR path work; board #228 merged after green checks | AI review orchestration is explicitly disabled prototype code; do not describe cross-provider reviews as automatic. #6/#7 remain open. |

## Research and the latest handoff

The latest owner direction is [#213](https://github.com/Ferrsir/semi-edge/issues/213): build a
SIM bot around the transparent `core_exposure_v1` market-exposure baseline while research
continues. Its SPY/QQQ/IWM rule is specified in merged #218. The index-ETF earnings treatment
is merged in #214, and its SIM limit-on-open prerequisite in #219. There is no baseline signal
implementation or durable daily loop yet. The baseline has no claim of alpha and no historical
pass gate. An eventual paper-order decision remains separate and follows a frozen forward
SIM ledger.

The registry records the completed named strategy studies, lead-lag H1, xtrend, H5, H6, H6b
and H4b as failed or retired. No new result or strategy approval is established here. Lead-lag
Stage C is deliberately blocked in code until F-423–F-426 are fixed; no passing Stage B relation
requires it now.

The active research track is [#221](https://github.com/Ferrsir/semi-edge/issues/221), PEAD on
U60H. Spec #222, frozen earnings-history fetcher #223, and engine/runner #224 are merged.
#224 has an exact-head Codex PASS at `e9091db`; the earlier review's runner tests were limited
by its read-only sandbox. This audit's complete suite executed those temporary-file tests.
The committed earnings validation report required by the runner is absent from this source
snapshot, and no PEAD result is committed. Acquisition completion and permission to run the
one-shot test therefore cannot be inferred. The audit did not open local acquisition files.

## Board and backlog reconciliation

At initial discovery, the only open PRs were dependency updates #225 and #226. The board still
listed many merged/closed PRs as pending and several rows put a second status in the dependency
column. Its finding counter said F-421 despite newer review findings through F-1115. The
execution-readiness reports also predate #213/#219/#224. Treat their dated historical details as
historical, and use this report plus current GitHub state for continuation.

Issues #4/#54/#71/#137/#141/#149/#155/#172 and several completed research issues remain open
despite merged or superseded deliverables. They need acceptance-based triage; this audit did
not close them merely because their PRs merged. #32 is explicitly a permanent audit-log issue.
No completion percentage is offered: these issues overlap and the board is not a reliable
denominator.

## Validation commands and limits

Executed from `../semi-edge.worktrees/codex-full-review-227` on the reviewed source:

```powershell
uv sync --locked --extra dashboard --group research
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check .
.venv/Scripts/ruff.exe format --check .
.venv/Scripts/mypy.exe
.venv/Scripts/python.exe -m bandit -r src scripts -ll -q
.venv/Scripts/python.exe scripts/governance/check_unsafe_config.py --root .
$requirementsPath = Join-Path $env:TEMP 'semi-edge-227-requirements.txt'
uv export --locked --all-groups --all-extras --no-emit-project --no-hashes --format requirements-txt --output-file $requirementsPath
.venv/Scripts/pip-audit.exe --strict --no-deps --disable-pip -r $requirementsPath
```

Results: **2,812 passed, 2 skipped**, 13 dependency deprecation warnings; Ruff and format pass;
mypy passes on 113 configured source files; Bandit has no medium/high finding; unsafe-config
has zero findings; pip-audit reports no known vulnerabilities in the locked dependency set at
the time checked. Skips: Windows symlink capability and the explicitly opt-in paper-account
smoke test. No paper smoke test was enabled. Dependency advisories can change after this date.

## Continuation order

1. Review and merge #229 after Claude PASS and green CI; it closes the two new safety/display gaps.
2. Implement the frozen #213 baseline signal and descriptive replay, then the durable SIM
   OrderManager/daily loop, with tested restart and unfinished-exit recovery. Keep each delivery
   in its own issue/branch/worktree and cross-provider review.
3. Deliver reconciliation, calendar scheduling, heartbeats and alerts before calling the bot
   unattended. Freeze the forward SIM ledger's duration and pass rule before starting it.
4. Complete the existing ADR-019 prerequisites/contract migration and port legacy fills without
   tuning strategy parameters or silently replacing historical research records.
5. Resume PEAD only through its frozen acquisition/report/one-shot gates. The existence of an
   engine and passing synthetic tests is insufficient authorization to consume a holdout.

Live trading remains prohibited. No running service, deployment, successful forward ledger,
or paper readiness is claimed by this report.
