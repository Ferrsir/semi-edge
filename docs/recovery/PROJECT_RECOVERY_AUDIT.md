# Project recovery audit

Audit date: 2026-11-28. Auditor: Claude Code (lead). `main` at
`c6bca4f43f793ac87df84bf1bfccdd74a080b9f2` (`docs(board): claim swing_v1 (#180) (#181)`).

Each statement is marked **[verified]** when it was checked in this session with the command or
API call named, or **[reported]** when it comes from `BOARD.md`, `AUDIT_REPORT.md` or a PR and was
not re-run here. A reported PASS or FAIL is another agent's verdict, not a result of this audit.
The raw outputs behind the verified statements (commands, data file hashes, result tables, API
responses) are in `docs/recovery/evidence/2026-11-28.md`.

## 1. Access during the audit

- `gh` was unauthenticated and `GH_TOKEN` was unset, so this session could read GitHub only through
  the public REST API and `git fetch`, and could not push, comment, label or open issues
  **[verified]**. Pushing goes through `gh auth git-credential`, so it also needs the token. The
  owner's fix is to restart Claude Code from `~/bin/agent-shell.ps1`, which loads the bot token.
- Effective rules on `main` (`GET /repos/Ferrsir/semi-edge/rules/branches/main`) **[verified]**:
  no deletion, no force push, linear history, squash-only PRs, code-owner review required, stale
  approvals dismissed on push, required checks `ci-required`, `integration-required`,
  `security-required` and `trading-safety-required` (not strict).
- Code-owned paths (`.github/CODEOWNERS`) **[verified]**: `.github/`, `AGENTS.md`, `CLAUDE.md`,
  `docs/governance/`, `scripts/governance/`, `.claude/`, `.codex/`, `config/risk.yaml`,
  `src/semiedge/{safety,risk,execution,backtest,ai}/`. Every backtest, execution and risk PR
  therefore needs the owner's (Ferrsir's) approval in the browser. Agents cannot provide it.

## 2. Open pull requests (17)

Heads from `git fetch origin pull/<n>/head` **[verified]**. "Contains" lists the open PRs whose
head is an ancestor of this one (`git merge-base --is-ancestor`) **[verified]**.

| PR | Head | Contains | Subject | Review state | Next action |
|---|---|---|---|---|---|
| #129 | 638ce24 | none | $5k risk profile, account models | Codex PASS [reported]; conflicts with `main` (`mergeable_state: dirty`) [verified] | Close as included once #152 merges (its commit is in #152) |
| #130 | 901936c | 129 | intraday_v1 replay at $5k | FAIL F-179 [reported, reproduced here] | Close as superseded by #152 |
| #152 | 05feb09 | 129, 130 | F-179 actual-fill cap for intraday replay | Claude PASS [reported]; `mergeable_state: clean` [verified] | **Owner code-owner approval, then merge.** First merge in the stack |
| #135 | cc0ad11 | 129, 130 | dip_v1 backtest | FAIL F-180, corrected in #158 [reported] | Land through #158 |
| #139 | 3efc1d8 | …135 | intraday_dip_v1 backtest | FAIL F-180, corrected in #158 [reported] | Land through #158 |
| #144 | f309c80 | …139 | gap_reversal_v1 backtest | FAIL F-180, corrected in #158 [reported] | Land through #158 |
| #158 | 0e89335 | …144 | F-180 actual-fill cap for dip/idip replays | F-180 fix Claude PASS; whole-PR FAIL because it lacks #152 [reported] | After #152 merges: merge `main` in, Codex exact-head re-review, owner approval |
| #160 | 3049d99 | …158 | orb_inplay_v1 | whole-PR FAIL inherited F-179 [reported] | Same, after #158 |
| #170 | af4a1fb | …160 | closing_momentum_v2 | whole-PR FAIL inherited F-179 [reported] | Same, after #160 |
| #178 | 9e15667 | …170 | skill_follow_v1 screen, dip_v1 replication | Codex review requested [reported] | Same, after #170 |
| #182 | b3ed4a0 | …178 | swing_v1, trend_v1, forward ledger | Codex review requested [reported] | Same, after #178 |
| #163 | 0828206 | none | same-day execution and SIM spec | FAIL F-188 [reported] | Author revises contracts (§5) |
| #164 | 8346e7a | none | client IDs, gateway contract, SimGateway | FAIL F-183 (P1), F-184..F-187 (P2) [reported] | Author fixes, Codex re-review |
| #166 | d7e36e4 | none | `TradingMode.SIM`, never submits | Codex PASS [reported]; clean [verified] | Owner code-owner approval |
| #167 | 4172d3f | 166 | SIM state DB, `dashboard --source sim` | Codex PASS [reported] | Merge after #166 |
| #157 | 04888ca | none | project-status snapshot refresh (Codex) | Needs Claude review [reported] | Claude exact-head review |
| #176 | 3169558 | none | Codex audit of SIM defects (docs) | Needs Claude review [reported] | Claude exact-head review |

### The backtest stack

```
main ── #129 ── #130 ──┬── #152 (F-179 fix)
                       └── #135 ── #139 ── #144 ── #158 (F-180 fix) ── #160 ── #170 ── #178 ── #182
```

#152 branched from #130 and was never merged into the upper branch, so every PR from #158 up still
has the intraday replay without the F-179 cap. The upper PRs do not need to be squashed into one.
Once #152 is on `main`, each layer merges `main` (conflicts are only in append-only
`AUDIT_REPORT.md` and `docs/DECISIONS.md`), gets an exact-head review and merges in order. Each
layer is one strategy with its spec, engine, tests and result document, so each stays reviewable.
Merging a failed strategy's engine keeps the research record and its reproduction command. It does
not activate the strategy: engines run only from `semiedge backtest-*` commands, and nothing in the
scheduler, SIM or paper path calls them.

**Dry run of that order [verified].** Branch `integration/f179-stack` (local) is #182 plus a merge
of #152. Conflicts: `AUDIT_REPORT.md` and `docs/DECISIONS.md`, both resolved by keeping both
sides. On that branch:

- `uv run pytest -q -p no:cacheprovider`: 2384 passed, 12 skipped (Windows symlink, opt-in paper
  smoke, 10 dashboard-extra cases), exit code 0.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` (87 source files): clean.
- #152's F-179 regressions with `intraday.py` from #182 restored: 9 failed, 1 control passed. With
  the merged file: all 31 actual-fill cases across intraday, dip, intraday_dip and gap_reversal pass.
- `swing.py` (#182) already caps fills by `fill - stop`, but no test exercised it. Commit `ea13c96`
  adds three cases; with the cap line removed, both gap-up cases fail and the favorable-fill control
  passes.

## 3. Actual-fill risk (F-179, F-180)

Every replay engine now has a cap that sizes the filled quantity against the actual slipped entry
minus the stop, never above the quantity reserved at the signal [verified by reading
`git grep max_risk_per_trade_pct` at #182 plus #152]:

| Engine | Used by | Cap at the fill | Regression tests |
|---|---|---|---|
| `backtest/intraday.py` | intraday_v1 | only in #152 | #152 (10 cases) |
| `backtest/dip.py` | dip_v1 | #158 | #158 |
| `backtest/intraday_dip.py` | intraday_dip_v1, gap_reversal_v1, orb_inplay_v1, closing_momentum_v2, skill_follow_v1 replay | #158 | #158 |
| `backtest/swing.py` | swing_v1, trend_v1 | #182 | `ea13c96` (this audit) |
| `backtest/engine.py` (on `main`) | momentum_v1 (retired) | **none** (F-189) | none |

The cap limits planned entry-to-stop risk. A stop that gaps, and exit slippage, can still lose
more than the budget. The specs say so, and it is the standard definition of risk per trade.

**F-189 (P1, Codex review of `ea13c96`, reproduced here).** The daily engine on `main` fills
`approved_shares` at the open without a cap. Codex's synthetic case: 10 shares filled at $16
with a $9.50 stop, $65 of risk against a $25 budget. This matches
`docs/specifications/phase2-4-interfaces.md` §3.2 step 3, which keeps the full quantity because
an `opg` market order cannot be withdrawn after the auction, and it is the same behaviour the
paper engine would have.

**F-200 (P2, found in this audit while checking F-189).** The replay caps from #152 and #158
reduce the quantity after the fill price is known. A broker cannot do that with a market order,
so the backtests model an order that cannot be placed: they shrink positions after gap-ups and
keep them after gap-downs. A proposed replacement is a price cap: send the reserved quantity as
a limit order at `stop + budget / qty` (no higher than the position cap allows), filled at the
open only and expiring after the open bar. It is a different execution model, not an equivalent:
with 10 reserved shares, a $9.50 stop and a $25 budget the limit is $12, so a $16 open buys
nothing where the resized replay buys 3 shares (Codex, F-202). It needs a spec amendment for
§3.2 and §6.3, the engine changes, and new replay results before any economic conclusion
carries over. Until then the replay caps stay (they keep
risk inside the budget), `engine.py` is left as specified, and no result depends on either for a
live decision, since no strategy has passed.

Coverage the directive asks for, against the tests that exist:

| Case | Covered | Where |
|---|---|---|
| Gap-up entry widens risk | yes | #152, #158, `ea13c96` |
| Gap-down entry (favorable fill) never increases quantity | yes | #152 (`favorable_fill`), `ea13c96` |
| Open at or below the stop cancels the entry | yes | ADR-008 tests, `test_an_open_at_or_below_the_stop_cancels_the_entry` |
| Maximum position size at the fill price | yes | `test_replay_respects_every_limit_and_conserves_cash` and per-engine equivalents |
| Pending-order exposure in the backtests | partly | `swing.py` reserves pending notional against gross exposure; the other replays have not been checked for it in this audit |
| Partial fills, fractional shares | no | Backtests fill whole shares at the bar open. Partial fills belong to the order manager (#21) and SimGateway (#164, F-183) |
| Portfolio allocation across simultaneous signals | yes | rank-order tests in each replay |

### Which historical results the corrections change

- **intraday_v1 (#130)**: re-run here with the cap
  (`SEMIEDGE_DATA_DIR=<cache> semiedge backtest-intraday --start 2024-12-16 --end 2026-11-13
  --equity 5000 --risk-profile 5k`, report `data/reports/intraday/2026-11-28-5k-ea13c96-f179/`)
  [verified]. Four of nine runs have identical summaries; five change end equity by at most
  $4.63. All nine still lose 4.6% to 5.3% and hit the 5% drawdown halt (2025-01-03 to
  2026-01-12). The FAIL stands. This
  re-run reads data already examined and corrects the record. It is not new evidence.
- **dip_v1 holdout**: its PASS needed both a signal-study gate and a positive unrestricted
  $5,000 net at 20 bps. Re-run here with the F-180 cap (`semiedge backtest-dip --period holdout
  --variant S1 --equity 5000 --risk-profile 5k`) [verified]: +$143 (+2.86%), maximum drawdown
  -6.20%, halted 2026-10-14, instead of +$181 (+3.6%) and -6.7%. The PASS stands. Its later
  replication FAIL is unchanged.
- **intraday_dip_v1, gap_reversal_v1** $5,000 figures were computed before #158's cap and are
  invalid as dollar results until re-run [reported: #158 says no market outcome was recomputed].
  Both failed on their development signal-study gates before any portfolio gate, so the verdicts
  stand.
- **orb_inplay_v1, closing_momentum_v2, skill_follow_v1, swing_v1, trend_v1** ran on engines that
  already had the #158 or `swing.py` cap [verified by ancestry: their engine commits are on top of
  #158]. They are unaffected by F-179 and F-180.

## 4. Open issues (33 open on 2026-11-28)

Priority: P0 financial or security critical, P1 execution/data correctness, P2 blocking
architecture, P3 research and features, P4 docs and cleanup. "Human" means only the owner can do
the next step.

| Issue | Title (short) | Priority | Status | Blocked by | Next action | Role |
|---|---|---|---|---|---|---|
| #146 | F-179 intraday actual-fill cap | P1 | fix in #152 | owner approval | Owner approves #152 | owner |
| #154 | F-180 dip/idip actual-fill cap | P1 | fix in #158 | #152 | Merge `main` into #158, re-review | claude + codex |
| #21 | Order lifecycle (T9) | P1 | part 1 merged; #164 FAIL; F-183 fixed locally at `a8646b9` | F-184..F-187 | Push `a8646b9` to #164, Codex re-review; then F-184..F-187 | claude |
| #162 | Same-day execution + SIM spec | P1 | #163 FAIL F-188; #166/#167 PASS | owner approval on #166 | Revise #163; owner approves #166 | claude, owner |
| #22 | Broker reconciliation, restart recovery | P1 | not started | #21 | Spec exists (phase2-4 §8) | codex |
| #23 | Position management, exits | P1 | not started | #21 | After #164 | claude |
| #24 | Scheduler / trading loop | P2 | not started | #21, #22, #23 | — | codex |
| #128 | $5k profile | P2 | in #129, also inside #152 | #152 | Close with #152 | claude |
| #131 | intraday_v1 replay | P3 | in #130, superseded by #152 | #152 | Close with #152 | claude |
| #137, #141, #145, #169, #173, #180 | Failed-strategy specs and backtests | P3 | PRs open, all FAIL their pre-registered tests | stack order | Merge as research records in stack order | claude |
| #149 | first-half-hour spec | P4 | superseded by #170 [reported] | — | Close after #170 merges | codex |
| #155 | status-site refresh | P4 | #157 awaits Claude | review | Claude reviews #157 | claude |
| #172 | Codex review of open Claude PRs | P2 | audit #176 awaits Claude | review | Claude reviews #176 | claude |
| #17 | Walk-forward + sensitivity | P2 | READY, never started | — | Needed by the lead-lag program (`docs/research/LEAD_LAG_RESEARCH_PLAN.md`) | claude |
| #18 | Corporate actions | P2 | core merged; coverage open | vendor evidence | Keep open | codex |
| #29 | Security e2e (§13) | P2 | core merged; e2e test open | — | Codex | codex |
| #71 | Backtest primitives (subtask #15) | P4 | WIP preserved, superseded by #75 | — | Close after confirming nothing unused remains | codex |
| #26 | Discord alerts | P3 | not started | #24 | — | codex |
| #27 | Docker, health checks, shutdown (TrueNAS) | P3 | not started | #24 | — | claude |
| #28 | AI research adapters | P3 | not started | — | Not on the critical path | codex |
| #30 | Paper vs backtest analysis | P3 | not started | a strategy in paper | — | codex |
| #31 | Live trading readiness research | P4 | research only; live trading prohibited | owner | No action | owner |
| #3 | Trusted AI review orchestration | P2 | prototype, disabled | #6 | — | claude |
| #4 | HUMAN: branch protection | P2 | ruleset active [verified] | — | Owner can close #4 after checking it against `docs/governance/main-ruleset.json` | owner |
| #6 | HUMAN: AI reviewer secrets | P2 | not done | owner | Owner | owner |
| #7 | Governance end-to-end test PRs | P2 | backlog | #3, #6 | — | claude |
| #54 | Governance tooling defects | P2 | partly fixed (#73) | — | Re-check remaining items | claude |
| #32 | Merge audit log (permanent) | — | permanent tracking issue | — | Never close | — |

## 5. Execution path: what exists and what is missing

The target path is SIGNAL, VALIDATE, RISK CHECK, SUBMIT, CONFIRM FILL, MANAGE POSITION, EXIT,
RECONCILE, LOG.

| Stage | On `main` | In open PRs | Missing |
|---|---|---|---|
| Signal | momentum_v1 scanner (retired); every other strategy only as a backtest | — | A validated strategy. None has passed (`docs/research/STRATEGY_REGISTRY.md`) |
| Validate / risk check | `semiedge.risk` manager (T8, #69): exposure incl. pending, halts, R16 earnings block | intraday entry proposals not started | Proposal type for same-day signals |
| Submit | paper-only client factory, submission guard (`safety/`) | client IDs, gateway contract, SimGateway (#164) | OrderManager |
| Confirm fill | state store (T9 part 1, #78) | SimGateway fills (#164; F-183 cash overfill fixed at `a8646b9`, F-187 malformed bars open) | Paper gateway adapter |
| Manage / exit | — | — | #23 |
| Reconcile | — | — | #22 |
| Log / dashboard | state store, dashboard (read-only) | SIM DB and banner (#166/#167) | Runner that writes orders, fills and equity |
| Schedule / deploy | — | — | #24, #26, #27 |

There is no automated trading loop on `main` or in any open PR. A working scanner is not a working
bot, and the dashboard shows no live strategy for that reason.

## 6. Data integrity

- **Placeholder bars (the SMCI failure class).** Alpaca daily SIP bars for SMCI include frozen
  sessions (H = L = O = C, volume 0) across its 2018-2020 delisting. In the first dip_v1 run they
  gave a zero ATR and three trades of +363R to +440R; that run is void and kept in
  `docs/results/dip_v1.md` [reported]. Current guards [verified by reading the loaders at #182]:
  `dip.py` and `skill_follow.prepare_daily` (also used by `swing.py`) mask any bar with H = L on
  volume under 1,000, and daily eligibility also needs ATR > 0. `intraday_dip._without_empty_bars`
  masks zero-volume 5-minute bars for intraday_dip_v1, gap_reversal_v1, orb_inplay_v1 and
  closing_momentum_v2. `intraday._grid` (intraday_v1) does not: a zero-volume bar counts as
  present because presence is tested on the close only (Codex, F-195). The daily `engine.py` was
  not checked. Each guarded engine carries its own copy of the rule, so a new engine can forget
  it. Next action (P2): one shared `semiedge.data` helper, applied by every loader including
  `intraday.py`, with a test that each loader uses it. The lead-lag pipeline must use that helper
  from the start.
- **Survivorship.** U16, U80, X60 and Y60 are current lists, not point-in-time constituents. Every
  results document carries the label [reported].
- **Earnings.** No point-in-time earnings history, so backtests do not apply the R16 blackout
  [reported, printed by `backtest-intraday`, verified].
- **Intraday gaps.** 61 symbol-sessions with a missing 5-minute bar in 2024-12-16..2026-11-13; the
  engines take no trades after a gap [verified, printed by the re-run].
- **Look-ahead.** `tests/safety/test_backtest_lookahead.py` and per-engine prefix tests (for example
  `test_signals_never_read_later_bars`) exist [verified, they pass in the suite above].
- **Data already examined.** Daily bars 2016-01-04..2026-11-13 (U16, U80, X60, Y60) and 5-minute
  bars 2024-11-13..2026-11-13 (U16 plus benchmarks), and for the 64 added U80 names over
  2024-12-16..2026-06-30 (`skill_follow_v1` development), have been read by at least one test. No 1-minute or
  quote data has been fetched. Minute bars for an earlier period are new resolution on dates whose
  daily outcomes are already known, so they are not untouched data. The only untouched data is
  forward data after 2026-11-13.

## 7. Human-only actions, in order

1. Restart Claude Code from `~/bin/agent-shell.ps1` so agents can push and use `gh` again.
2. Approve #152 in the browser as code owner. Agents then merge it and close #129 and #130 as
   included.
3. Approve #166 (SIM mode, Codex PASS).
4. Run Codex for exact-head reviews of #158 onward after each `main` refresh, and of this audit PR.
5. Approve each stack layer (#158, #160, #170, #178, #182) after its review.
6. #6 reviewer secrets, when the owner wants trusted CI reviews (#3).

## 8. Agent next actions, in order

1. Push `feature/recovery-audit` (this file, the strategy registry and the lead-lag research plan)
   as a docs PR; Codex reviews it.
2. Push `ea13c96` (swing fill-risk tests) onto #182's branch after #182 is refreshed on `main`.
3. Push `a8646b9` (F-183: pending buys reserve buying power, an unaffordable fill is rejected; 12
   of 15 new cases fail on `8346e7a`, full suite 2297 passed / 12 skipped) to #164 for Codex
   re-review. Then F-184..F-187, then revise #163 for F-188.
4. Write the F-200 spec amendment (price-capped entries) and put it to the owner, since it
   changes §3.2 and §6.3. F-189 needs the same amendment plus the matching `engine.py` change.
5. Claude reviews Codex #176 and #157.
6. Shared placeholder-bar helper (§6).
7. Lead-lag program, step 1 (data audit of 1-minute SIP bars) only after the plan is merged, as
   the plan requires.
