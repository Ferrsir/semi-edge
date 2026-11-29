# Specification: same-day execution and SIM mode

Status: **Specified, not implemented (issue #162).** Amends `phase2-4-interfaces.md` §6 (order
lifecycle), §9 (position exits), §10 (scheduler) and §12 (dashboard) for **same-day strategies**:
`intraday_v1`, `intraday_dip_v1`, `gap_reversal_v1`, `orb_inplay_v1`, `closing_momentum_v1` and any
later strategy that produces `semiedge.backtest.intraday_dip.Signal`s on 5-minute bars. The daily
(`momentum_v1`, `dip_v1`) rules in those sections are unchanged. Where this file and §6/§9/§10/§12
differ, this file governs same-day strategies only.

The goal: one execution path, with two interchangeable gateways. **SIM** fills against live 5-minute
bars and never contacts the broker. **PAPER** sends orders to Alpaca paper. Both write the same state
DB rows (§5), so the dashboard shows SIM and PAPER trading identically, labelled by mode. No strategy
is approved for SIM or PAPER by this spec; that needs a passing pre-registered backtest, or an explicit
owner decision recorded as an ADR.

## 1. Strategy interface (pure)

```python
class SameDayStrategy(Protocol):
    name: str                               # e.g. "orb_inplay_v1"
    variant: str                            # the variant selected by its pre-registered test
    def signals_at(self, session: date, k: int, bars: Mapping[str, SessionBars],
                   context: StrategyContext) -> tuple[Signal, ...]: ...
        # every Signal satisfies Signal.k == k and uses bars 0..k only (truncation test, §7)
```
`StrategyContext` carries what the backtest modules already compute from earlier sessions (prior
daily close and ATR, RVOL history, SMH bars for the session so far). Each backtest module gets a thin
adapter that calls its existing `session_signals` on bars truncated at `k`. The truncation tests that
already exist per strategy are the no-look-ahead guarantee; the adapter adds one parity test (§7).

## 2. Run modes (extends the §10.3 mode matrix)

| `TRADING_MODE` | `ENABLE_ORDER_SUBMISSION` | Gateway | State DB | Behaviour |
|---|---|---|---|---|
| `sim` | false (true is a SafetyViolation) | `SimGateway` | `{data_dir}/sim/state/semiedge.sqlite3` | live 5-minute bars, simulated fills, **zero broker calls**, no credentials needed beyond market data |
| `paper` | false | `AlpacaPaperGateway` | `{data_dir}/state/semiedge.sqlite3` | full loop with broker reads; every intent ends `dry_run` |
| `paper` | true | `AlpacaPaperGateway` | `{data_dir}/state/semiedge.sqlite3` | paper order submission |

`sim` is a new `TradingMode` value; `assert_order_submission_allowed` refuses it as it refuses
`scanner`. A SIM DB's `meta.data_source` is `"sim"`, and the store refuses to open a SIM DB in paper
mode and the reverse (same rule as the real/synthetic separation, F-043). The SIM DB has its own
namespace (§6.2), so its client IDs can never be adopted by reconciliation of the paper DB.

## 3. Order lifecycle changes (amends §6.1 and §6.3)

- **Entries:** `order_type="market"`, `time_in_force="day"`, `order_class="simple"`, submitted in the
  first `bar_submit_seconds` after the decision bar's close is confirmed (the bar `k+1` open is the
  target fill time, as in the backtests). The §6.1 gateway guard "BUY only with `opg`" becomes "BUY
  only with `opg` for daily strategies, or `day` market for same-day strategies". The strategy class
  is recorded in the order intent, never inferred.
- **Valid-until:** an entry intent is valid only until bar `k+1`'s open plus `bar_submit_seconds`.
  It is never submitted later and never chased.
- **Protection:** after an entry fill, one protective sell for exactly the filled qty:
  - with a finite target: `order_class="oco"` (limit = target, stop = stop), `time_in_force="day"`;
  - with no target (`orb_inplay_v1`): a simple `stop` sell, `time_in_force="day"`.

  The gap rule of §6.3 applies unchanged (a fill at or beyond a level → `flatten`, no protection).
  The protection deadline (§6.3) applies.
- **Flatten:** at the last bar's open (15:55 on a full day, 12:55 on a 13:00 close),
  cancel → confirm → re-read → market `day` sell for the remaining qty (the §9.1 sequence). Nothing is
  held past the close. A position still open after `close − 1 minute` → `PROTECTION` halt and alert.
- **Risk:** sizing re-checks the actual fill against the risk budget, exactly as the backtests do
  after F-179/F-180 (#152, #158). The risk manager's per-trade, position, gross, positions, daily-loss
  and drawdown checks (§2) apply unchanged, with the `5k` profile for the $5,000 account.
- **PDT:** in `paper` mode under $25,000 equity, an entry is refused when it would be the fourth day
  trade in five sessions (Alpaca would refuse it too). In `sim` mode the account model is chosen at
  startup (`unrestricted`, `margin_pdt` or `cash`, the backtests' three models) and recorded in the DB.

## 4. SimGateway (new; implements `BrokerGateway`)

```python
class SimGateway:   # implements BrokerGateway; no network, no credentials
    def __init__(self, bars: LiveBarFeed, *, slippage_bps: float, account: SimAccount,
                 clock: Clock, namespace: str) -> None: ...
```
- `send_order` records the order and returns `accepted`. A market `day` BUY or SELL fills at the next
  5-minute bar's open plus/minus slippage, when that bar arrives. Stop and limit legs fill by the
  backtests' bar rules: a gap through the level fills at the open, the stop wins a tie, and a limit
  fills at its price.
- Fills are reported through `list_fills` with deterministic activity IDs, so the normal
  `ingest_order_fills` path (§6.4) is used. Positions and equity are never written directly.
- `get_account_snapshot` returns the simulated account (cash, settled cash for `cash`, equity marked
  at the last bar close). `get_positions` returns the simulated broker positions.
- The same guards as `AlpacaPaperGateway`, except the paper-client check: no shorting, positive integer
  qty, allowed order classes only, client IDs parsed with its namespace.
- Slippage defaults to the strategy's pre-registered decision level (for example 10 bps for
  `orb_inplay_v1`).

## 5. Scheduler changes (amends §10.2)

A new job `BAR_CLOSE(S, k)` runs at the close of every 5-minute bar `k` plus `bar_settle_seconds`:
1. fetch and validate that bar for the universe (the existing intraday fetch, #118);
2. `sync_open_orders` and `ensure_protection`;
3. if `k` is a decision bar and no halt is active, `signals_at`, then the risk manager, then stage
   entries;
4. `submit_staged(kinds={"entry", "flatten"})`;
5. record a `broker_intraday` equity snapshot and a heartbeat.

`PRE_OPEN` is not used by same-day strategies. `POST_CLOSE(S)` records the `broker_close` equity
snapshot, reconciles, and asserts that no position is open. A late bar (not available by
`k + bar_late_seconds`) skips that bar's decisions and is recorded. Late entries are never submitted.

New `EngineConfig` fields (all required, validated): `bar_settle_seconds` (≥ 5),
`bar_late_seconds` (> `bar_settle_seconds`), `bar_submit_seconds` (≥ 5).

## 6. Dashboard (amends §12)

- `semiedge dashboard --source cache|synthetic|sim` opens exactly one DB. The mode banner shows
  **SIM — NO ORDERS SENT** for a SIM DB, **PAPER** for the paper DB.
- Pages unchanged in structure. Positions show the stop, the target (or "held to 15:55"), the
  strategy and variant. Trade history shows each round trip with entry and exit bar times, the exit
  reason (target, stop, gap, flatten) and the dollar P&L. Overview shows today's realised P&L, open
  P&L and day-trade count (for `margin_pdt`).
- The 60-second auto-refresh (#127) already covers live updates.

## 7. Acceptance

- **Parity:** a SIM run over cached bars of a past window produces exactly the backtest's portfolio
  trade list for the same strategy, variant, account model, slippage and equity: same symbols, bars,
  shares, exit reasons, and prices to the cent.
- **SIM safety:** zero calls to any Alpaca trading endpoint (a fake client factory that fails if called);
  `ENABLE_ORDER_SUBMISSION=true` with `sim` → SafetyViolation; a SIM DB refused in paper mode and the
  reverse.
- **Same-day:** no position is open after the last bar; flatten uses cancel-confirm-sell; a missing last
  bar flattens at the next available price and alerts.
- **Order guards:** `day` market BUY allowed only for a same-day strategy intent; `opg` rules for daily
  strategies unchanged (existing tests stay green).
- **Look-ahead:** each adapter's `signals_at(k)` equals the backtest's signals at `k` on truncated bars.
- **Dashboard:** AppTest smoke test of every page on a SIM fixture DB, with the SIM banner on every page.

## 8. Order of work

1. This spec (docs; review: Codex).
2. T9 part 2: `semiedge.execution.client_ids`, gateway types and `SimGateway`, `OrderManager` for
   same-day intents (code-owned; owner approval).
3. T11/T12: flatten and `BAR_CLOSE` loop; `semiedge run --mode sim`.
4. The dashboard `--source sim`.
5. `AlpacaPaperGateway` same-day support, plus the documented manual paper check that Alpaca accepts
   `day` market entries and `day` OCO/stop exits (§6.3), recorded as an ADR.

## 9. Revisions for F-188 (Codex review of `0828206`, #172)

These sections are normative and replace anything above that conflicts with them.

### 9.1 Client IDs and the store key for repeated same-session decisions

- The ID gains the decision bar: `se1-{ns}-{kind}-{YYYYMMDD}-b{kkk}-{SYMBOL}-{attempt}`, where
  `kkk` is the zero-padded 5-minute bar index `k` of the decision (000..077). Daily strategies keep
  the existing form without the `b{kkk}` part; the parser accepts both forms and returns `bar=None`
  for the daily form. Both fit in Alpaca's 48-character limit (the longest same-day ID, with a
  10-character symbol and attempt 99, is 43 characters; the daily form is 38).
- The store's uniqueness key for an entry intent becomes `(session, symbol, bar)`, with `bar=NULL`
  for daily intents, so a symbol can be entered again later in the same session after its first
  round trip closed. A second entry intent for a symbol is refused while an earlier position or
  open order for that symbol exists (one position per symbol, as the backtests).
- Migration: a new nullable `bar` column on `orders`; existing rows keep `NULL`; the daily
  uniqueness rule is unchanged for `NULL` rows. A migration test opens a pre-migration DB.

### 9.2 Protection without a target

- `OrderRequest` gains `order_type="stop"` for a simple protective SELL with `stop_price` set and
  no `limit_price`; it is allowed only as kind `protection` for a same-day strategy with no target.
  Its fill rule in SIM matches the backtests: a gap through the stop fills at the open, otherwise
  at the stop, slippage applied.
- Strategies with a finite target keep the `day` OCO.

### 9.3 What happens when the last bar is missing (normative), and parity

- Live behaviour (SIM and PAPER) is normative: the flatten is triggered by the clock (§9.4), not by
  the arrival of the last bar, and the position is sold at the next available price.
- The backtests stand in the last known close when the last bar is missing. The two cannot agree
  on those days, so the parity acceptance test (§7) compares SIM and backtest trade lists only on
  sessions whose flatten bar exists for every traded symbol, and reports how many sessions and
  trades it excluded. On the excluded days the SIM result is the one that would have happened.

### 9.4 Clock-triggered flatten

At the flatten time (15:55 on a full day, `close - 5 minutes` on an early close), whether or not
that bar has arrived, for every open position:

1. request cancellation of its protective order(s);
2. confirm the cancel within `flatten_cancel_seconds` (re-reading the order until it is
   terminal); a protective order that filled meanwhile closes the position and ends the sequence;
3. re-read the position from the gateway;
4. send a market `day` SELL for exactly the remaining quantity and confirm its fill within
   `flatten_fill_seconds`.

If a cancel is not confirmed, or the sell is rejected or unfilled within its time, the engine
raises a `PROTECTION` halt, alerts, and retries the whole sequence until `close - 1 minute`. A
position still open after `close - 1 minute` stays a `PROTECTION` halt that only the owner clears.
New `EngineConfig` fields, all required and validated: `flatten_cancel_seconds` (5..60),
`flatten_fill_seconds` (5..120).

### 9.5 Acceptance additions

- Two entries in one symbol and session produce two distinct IDs and two store rows; a third
  while the second is open is refused.
- A stop-only protection order round-trips through SimGateway and the paper gateway's guards.
- The flatten sequence runs when the 15:55 bar never arrives (SIM test with a feed that stops at
  15:50), and every failure path ends in a `PROTECTION` halt with an alert.
- The parity test prints the excluded sessions and trades.

### 9.6 Revisions after the Codex re-review of `96631c0` (F-346..F-350)

These refine §9.1 to §9.5; where they differ, this section governs.

**F-346: identity end to end.** The ID's kind field is the existing two-letter code (`en`, `pr`,
`tx`, `fx`), so §9.1's template reads `se1-{ns}-{code}-{YYYYMMDD}-b{kkk}-{SYMBOL}-{attempt}`
(43 characters at most; daily 38). `next_attempt(kind, session, symbol, bar)` counts attempts
within one `(kind, session, symbol, bar)` key, starting at 1; a second entry at a later bar is a
new key with attempt 1, a retry of the same decision is attempt n + 1. `bar` is carried on
`OrderIntent`, the `orders` row, the `positions` row opened from it, and every protection,
time-exit and flatten intent derived from that position (they use the position's entry bar), so
reconciliation can match every broker order to the decision that caused it. Migration adds a
nullable `bar` to `orders` and `positions`; `NULL` keeps today's daily meaning.

**F-347: stop-only positions through state and risk.** For a same-day strategy with no target:
`EntryProposal.target`, `PositionRecord.target` and `positions.target` become nullable (SQL
migration drops `NOT NULL` on `positions.target`; daily strategies still require it and the store
refuses a daily row without it). The risk manager checks `target > entry_reference` only when a
target is present. `OrderIntent.order_type` gains `"stop"`, and the store's constraints allow it
only for kind `protection` with a `stop_price` and no `limit_price`. A migration test opens a
pre-migration DB, and a round-trip test carries a stop-only position from proposal to closed
trade.

**F-348: a retried flatten adopts the earlier one first.** Before step 1 of each attempt, the
engine looks up every earlier `flatten` order for that position by client ID, ingests its fills,
and if it is still working, requests cancellation and confirms it within
`flatten_cancel_seconds`. Only then does it re-read the position and send a new flatten (next
attempt number) for the remaining quantity. A flatten whose status cannot be determined is
treated as working until the gateway answers; the sequence never sends a second sell while one is
unresolved, so the no-short guard can never block recovery.

**F-349: entries stop before the flatten.** From the flatten time on, no entry is staged or
submitted for the session. Step 0 of the flatten sequence, for every symbol: cancel every working
or unknown entry order, confirm the cancels, ingest any fills they produced, and only then read
the positions to flatten. An entry that fills during this step is included in the flatten
quantity because the position is read afterwards.

**F-350: SIM time is feed time.** In SIM the engine clock is the bar feed's time: deadlines are
measured from bar times, an order becomes executable at the open of the next bar that arrives,
and the flatten sell fills at the open of the first bar after the flatten time. If the feed ends
before any such bar (the stopped-feed test), the SIM position is marked at its last close as
`flatten_no_bar`, the engine raises the `PROTECTION` halt, and the trade is reported separately;
there is no price to fill against, so none is invented. PAPER uses the wall clock and the
broker's fills as in §9.4. The acceptance test in §9.5 for a feed that stops at 15:50 therefore
expects `flatten_no_bar` plus the halt in SIM.

### 9.7 Revisions after the Codex re-review of `cdaf12c` (F-351..F-355)

These refine §9.1 to §9.6; where they differ, this section governs.

**F-351: one entry ID per decision, retries reuse it.** An entry intent is unique per
`(session, symbol, bar)` and always has attempt 1. Re-sending it after a transport failure reuses
the same client ID (§6.2), so the broker's duplicate-ID refusal keeps it idempotent; a rejected or
expired entry is never re-sent (it is past its valid-until anyway). Attempt numbers above 1 exist
only for protection and flatten orders that replace an earlier one for the same position
(§9.6, F-348), allocated by `next_attempt` within `(kind, session, symbol, bar)`.

**F-352: which bar an order can fill on.** A market entry or flatten sent after bar k closes can
fill only at the open of bar k + 1 (with the gap and slippage rules). Protection placed right
after its entry filled is live for the rest of that entry bar and is checked against that bar's
low and high without a gap test, then against later bars with the gap test, exactly as
SimGateway (#164) and the backtests do. §9.6's "next arriving bar" applies to market orders only.

**F-353: the flatten fills at the flatten bar's open.** The flatten time is the start of the last
regular bar (15:55, or `close - 5 minutes`). The flatten sequence runs when bar 76 (15:50) closes,
which is at 15:55, before any processing of bar 77, so its market sell fills at bar 77's open,
the backtests' `flat_1555` price. "The first bar after the flatten time" in §9.6 means the first
bar whose start is at or after the flatten time.

**F-354: two SIM clocks.** Replay SIM (cached bars) runs on feed time, as §9.6 says. Live SIM runs
on the wall clock: the flatten sequence starts at the flatten time whether or not bar 76 arrived,
and a live feed that has delivered no bar for a traded symbol by `flatten time +
flatten_fill_seconds` is a stall: the position is marked at its last close as `flatten_no_bar`,
the `PROTECTION` halt is raised and an alert is sent. A stall at any time of day also raises a
`DATA` halt after `bar_late_seconds` (§5), which blocks new entries.

**F-355: a missing fill bar cancels the entry, in SIM as in the backtests.** A market entry whose
symbol has no bar at k + 1 is cancelled with reason `missing_fill_bar` and never fills later,
matching the backtests' `_try_fill`. SimGateway (#164) changes accordingly: an entry that does not
fill on its first bar after submission is expired, and a test covers it. Parity then needs no
exclusion for missing entry bars; §9.3's exclusion stays only for missing flatten bars, whose live
outcome differs by design.

### 9.8 Revisions after the Codex re-review of `00ba761` (F-356..F-359)

**F-356: SIM deadlines are bar deadlines.** In SIM (replay and live), a fill becomes known when the
bar that prices it completes. So in SIM, `flatten_fill_seconds` and the `close - 1 minute` check
are measured from the completion of the bar that should price the order: the flatten sell priced at
bar 77's open is confirmed when bar 77 completes, and is late only if that bar has not arrived by
its end plus `bar_late_seconds` (then §9.7's stall rule applies). PAPER keeps the wall-clock
deadlines of §9.4, because the broker reports fills as they happen.

**F-357: the gap refusal belongs to the entry, not to a flatten.** Every same-day entry request
carries its planned stop and (if any) target. SimGateway applies the backtests' rule at the fill
bar: if the open is at or below the stop, or at or above the target, the entry is expired with
reason `gap_through_stop` or `opened_at_target` and no position exists, exactly as
`intraday_dip._try_fill`. In PAPER a market entry cannot be withdrawn once it reaches the open, so
the §6.3 flatten after an over-the-level fill remains PAPER's behaviour; the parity test compares
SIM with the backtest only, and PAPER-versus-SIM differences are reported, not hidden.

**F-358: fill-time sizing depends on ADR-019.** The backtests shrink the quantity after seeing the
fill, which no PAPER order can do (F-200). How same-day entries cap their risk is decided by
ADR-019 (PR #190, owner decision). Until it is decided, the OrderManager is implemented for SIM
only, and SimGateway applies the backtests' rule (the quantity is the smallest of the reserved
quantity, the actual-risk cap, the position cap and the cash cap, computed at the fill) so SIM
keeps parity with the backtests. If ADR-019 option B is accepted, both the backtests and SIM switch
to the limit-at-cap entry, and PAPER sends exactly that order.

**F-359: parity is compared one session at a time.** Same-day strategies are flat every night,
so each session's SIM-versus-backtest comparison starts both from the backtest's own
start-of-session account (cash, settled cash, day-trade count, halt state). A session excluded
under §9.3 therefore cannot change the comparison of any later session. The test reports, per
session, the trade-list match and the excluded sessions.

### 9.9 Revisions after the Codex re-review of `52a4c37` (F-366..F-370)

**F-370 and F-357: the entry fill rule comes from the strategy.** Same-day strategies do not share
one entry rule (intraday_v1 tests risk on the slipped fill with a minimum-risk threshold; the
intraday_dip family refuses opens through the stop or at the target). Each strategy adapter (§1)
therefore exposes the same fill function its backtest uses (`entry_fill(bar, signal, slippage)`
returning a price or a refusal reason), and SimGateway calls it at the fill bar. §9.8's universal
gap rule is replaced by this. Parity then holds per strategy by construction, and a test asserts
the adapter calls the backtest module's own function.

**F-366: a flatten whose bar is missing.** The flatten sell stays working. It fills at the open of
the next bar of that symbol in the same session (slippage applied), recorded as `flatten_late`.
If no bar of that symbol arrives before the session close (or the replay ends), the position is
marked at its last close as `flatten_no_bar`, the `PROTECTION` halt is raised, and the order stays
working into the next session's first bar, where it fills at the open; the halt is cleared only
by the owner. The "next bar only" rule of §9.7 applies to entries, not to flatten sells.

**F-367: bar 76 is processed before the flatten.** The flatten sequence starts only after BAR_CLOSE
has finished bar 76 (its fills, protection checks and exits), that is at 15:55 plus
`bar_settle_seconds`. If bar 76 is late, the sequence waits until 15:55 plus `bar_late_seconds`,
then processes whatever bar 76 data exists, then flattens. A protective stop crossed in bar 76 is
therefore booked as a stop exit before any cancellation.

**F-368: a reduced fill ends as canceled with a partial quantity.** Under §9.8's SIM-only interim
rule, an entry for 100 shares that the caps reduce to 80 is reported as a fill of 80 followed by
cancellation of the remaining 20: terminal status `canceled` with `filled_qty = 80`, the same
shape as a broker partial fill that is then canceled. Protection is sized to the filled 80. The
store accepts `canceled` with a positive filled quantity (as it does for partial fills today).

**F-369: drawdown is measured at the session close.** For same-day strategies the risk manager's
drawdown peak is updated only from session-close equity, matching the replays; intraday highs do
not raise the peak. The daily-loss check is unchanged. A test drives an intraday rise and
retracement and asserts that SIM and the replay make the same entry decisions.

### 9.10 Revisions after the Codex re-review of `d1380d1` (F-371..F-373)

**F-371: drawdown cadence comes from the strategy too.** The replay families differ:
`intraday.replay` tests intraday equity against a close-based peak, `intraday_dip.replay` tests
only at the session close. Each adapter declares the cadence its replay uses
(`drawdown_check: "intraday" | "close"`), and the risk manager applies that one; the peak is
always updated from session-close equity. This replaces the single rule of §9.9 (F-369).

**F-372: the missing-flatten cutoff is the bar deadline, not the session close.** "No bar arrives"
in §9.9 (F-366) means no bar of that symbol by the end of the session's last bar plus
`bar_late_seconds` (the §9.8 deadline). A last bar delivered within that window prices the flatten
normally; only after it does the `flatten_no_bar` path apply.

**F-373: sequencing in bar terms.** For a session of `n` bars (78 on a full day), the flatten
sequence runs after BAR_CLOSE has finished bar `n - 2`, at `close - 5 minutes` plus
`bar_settle_seconds`, and the flatten fills at bar `n - 1`'s open. §9.9's "bar 76" and "15:55" are
the full-day case of this rule.

### 9.11 Revision after the Codex re-review of `804465b` (F-376)

**F-376: the exit fill rule comes from the strategy as well.** The replay families also differ on
exits: `intraday.replay` fills a target at the target price even when a later bar opens above it
(reason `target`), while `intraday_dip._bar_exit` fills that gap at the open (`target_gap`).
Each adapter therefore also exposes the bar-exit function its backtest uses
(`bar_exit(bar, position, k, n)` returning a reason and price, or nothing), and SimGateway prices
protective exits with it instead of the shared rule in §4. The adapter is the single source of
both fill rules, so SIM reproduces each family's prices and reasons by construction. Acceptance
adds one parity case per family for a bar that opens above the target and one for a bar that opens
below the stop.

### 9.12 Scope of parity and portfolio policy (Codex re-review of `f7eb35e`, F-381..F-385)

Exact parity is promised for one replay family only: the `intraday_dip.replay` family, which
`intraday_dip_v1`, `gap_reversal_v1`, `orb_inplay_v1`, `closing_momentum_v2` and the
`skill_follow_v1` intraday candidates use. `intraday_v1` (FAILED and retired) has its own replay
with different targets, daily-loss timing, trigger consumption, fill order and exposure valuation;
it is out of scope for SIM parity. A future strategy outside the family needs its own adapter
section before it can run in SIM.

For the family, the SIM decision step does not re-implement portfolio policy; it calls the
replay's own functions through the adapter, so each rule holds by construction:

- **F-381 targets:** the position's stop and target are the signal's (`Signal.stop`,
  `Signal.target`), fixed at the decision, not recomputed from the fill.
- **F-382 daily loss:** checked only at a bar that has signals and no drawdown halt, against
  start-of-session equity, and latched for the rest of the session (the replay's rule).
- **F-383 triggers:** every signal at bar k is a candidate unless its symbol is held or pending;
  there is no per-setup consumption memory in this family, so repeated same-symbol entries (§9.1)
  follow from the signals alone.
- **F-384 fill order:** entries pending for the same bar fill in ascending symbol order, so a cash
  cap binds the same way as in the replay.
- **F-385 exposure:** admission uses the replay's `_admit`: held positions valued at their fill
  cost, pending entries at the signal close, with the position-count, risk, position, gross, cash
  and PDT limits it already applies.

The shared risk manager still runs. In live SIM and in PAPER it is binding, because a safety
check outranks parity; in the parity acceptance test it runs report-only, and every refusal it
would add beyond the replay's is listed as a parity deviation rather than silently changing the
trade list. Acceptance adds one parity case per policy above.
