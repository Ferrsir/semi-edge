# Specification: `core_exposure_v1`, a market-exposure baseline for the SIM bot

Status: **PROPOSED 2026-11-30 (#213), before any `core_exposure_v1` statistic.** The rules are
fixed by the commit that merges this file (ground rule 3). A change needs a dated change-log entry
and a reason, made before looking at the new results.

## What this is, and what it is not

The owner decided (2026-11-30, #213) to build the bot end to end while research continues. It
needs a strategy that is simple, transparent and safe to run unattended. This is that strategy.
It is a **baseline**: long index ETFs while they are above their 200-day average, out
otherwise. It is **not** a claimed edge. Over 16 tested hypotheses, holding SPY was the only
thing that consistently earned. This rule is a careful way of holding the market, with stops
that the existing risk manager can size, and it is expected to earn less than the index in rising
markets because at most 75% of the account is invested.

Its purpose is to exercise every part of the bot (signals, the independent risk manager, the SIM
gateway, stops, the state database, scheduling, alerts and the dashboard) on a rule whose
behaviour is easy to check by hand. Any research strategy that later passes its tests replaces it
through the same pipeline.

## Disclosure

- The 200-day rule on index ETFs is public, decades-old folklore, chosen for transparency, not
  for any result on this project's data.
- `xtrend_v1` (monthly cross-asset trend on 10 ETFs, dividend-adjusted, 2017-2026) FAILED its
  gates (`docs/results/xtrend_v1.md`). Its results on SPY, QQQ and IWM were seen. That is one
  more reason this spec makes no claim of edge and has no historical pass gate.
- Daily bars of SPY, QQQ and IWM were read by earlier strategies (benchmarks and `xtrend_v1`).

## Universe and data

SPY, QQQ and IWM. Alpaca SIP daily bars, split-adjusted (`config/app.yaml` data settings), on the
XNYS calendar. No other symbol is ever traded by this rule. Earnings: these three ETFs are
verified to have no earnings (ADR-020, `semiedge.risk.index_etfs`), so R16 passes for them.

## Signal (after each completed session `t`)

For each symbol, with `C_t` the close of `t`:

- `SMA200_t`: mean of the 200 closes up to and including `t`;
- `ATR14_t`: Wilder's 14-session average true range (`semiedge.indicators.core.atr`);
- **eligible** if `C_t > SMA200_t`, with both defined. A symbol with fewer than 200 closes, a
  missing close at `t`, or an undefined ATR is not eligible (fail closed, with the reason
  recorded).

## Entries

At the close of `t`, for each eligible symbol with no open position and no pending order, a
long-entry proposal for session `t + 1` goes to the risk manager with:

- `entry_reference = C_t`;
- `stop = C_t - 3 * ATR14_t`;
- `target = C_t + 10 * ATR14_t`. This far target exists because the risk manager (R07) and the
  OCO protection require one. Reaching it is an ordinary exit;
- `proposed_shares = semiedge.risk.sizing.propose_position_size(E, C_t, stop,
  max_risk_per_trade_pct, max_position_pct).shares`, with `E` the account equity after the close
  of `t` and the two fractions from `config/risk_5k.yaml`;
- `rank` fixed by symbol: SPY 1, QQQ 2, IWM 3. The manager processes proposals in `(rank,
  symbol)` order, so this is the order in which gross exposure is used up.

The risk manager approves or rejects every proposal and may only lower its size, under the
unchanged `5k` profile: 1% of equity at risk, at most 25% of equity per position, 75% gross,
3 positions, daily-loss and drawdown halts. A proposal with `proposed_shares = 0` is rejected
(R17), with its reason recorded. On a $5,000 account the 25% cap usually binds, so each position
is about $1,250.

**Entry order (ADR-019).** An approved entry of `q = approved_shares` is a limit order on the
open of `t + 1` at the cap price `L = min(stop + B / q, A / q, R / q)`, where `B` is the risk
budget (`max_risk_per_trade_pct * E`), `A` the position cap (`max_position_pct * E`), and `R` the
gross capacity left for it. Approved entries are priced in the manager's `(rank, symbol)` order:
`R = max_gross_exposure_pct * E - X - (sum of q_j * L_j over the entries priced before it)`, with
`X` the open positions valued at their closes of `t` plus any other pending buy at its limit. So
even if every entry fills at its limit, gross exposure stays within the unchanged 75% ceiling at
the closes of `t`. If `L <= stop` the entry is not submitted, with reason `gross_capacity`. In SIM it fills
at the first 5-minute bar's open plus slippage only if that slipped price is at or below `L`, at
full size; otherwise it is not filled, the reason `entry_over_risk_cap` is recorded, and nothing
is resubmitted that session. A gap up therefore skips the entry instead of breaching the budget.
**Prerequisite (gateway change, its own PR and review before the SIM loop runs this rule):** the
SIM gateway accepts market and OCO orders only today, and it accepts a buy only for a symbol whose
price it has already seen in a bar. The change must add:

- the limit-on-open entry above, filled or left unfilled on the session's first 5-minute bar;
- a buying-power reservation for a limit entry at `q * L` (the most it can cost before slippage),
  checked again at the fill as today;
- no dependence on an earlier bar: a limit entry is accepted before the session's first bar
  even when the gateway has seen no price for the symbol (a cold start or a restart), because its
  limit price bounds its cost. The first bar is still the fill bar and is not consumed early.

## Protection and exits

- **Invalid entry fill (phase2-4 §6.3 gap rule):** if the slipped entry fill price is at or below
  the stop or at or above the target, no OCO is placed; the filled quantity is sold with a `day`
  market order on the next 5-minute bar, with reason `entry_through_level`.
- Otherwise an OCO (stop and target, exactly the position's quantity) protects the position. SIM
  orders are `day` orders, so the OCO is placed again at the start of every session while the
  position is open (sequence below).
- **Trailing stop:** after each close `t` with an open position, if `ATR14_t` is defined the
  stop becomes `max(previous stop, C_t - 3 * ATR14_t)`. It never moves down. If `ATR14_t` is
  undefined, the stop stays at its previous value, the reason `atr_undefined` is recorded and an
  alert is sent; the position stays protected. The target stays fixed.
- **Trend exit:** if `C_t <= SMA200_t`, or `C_t` or `SMA200_t` is undefined, the position is
  marked for a trend exit: it is sold with a `day` market order on the first 5-minute bar of
  `t + 1`, and no OCO is placed for it that session.
- Stop and target fills follow the SIM gateway's rules (gap-through fills at the open, stop
  first on a tie).
- After any exit, the symbol can be entered again on a later close by the entry rule.

**Order of work at the start of each session**, before the first 5-minute bar is processed:

1. Start the session in the gateway (this expires the previous session's `day` orders and settles
   cash).
2. Reconcile: re-read orders, fills and positions from the gateway and record every expiry and
   fill. Local state that disagrees with the gateway raises a RECONCILIATION halt and alert.
3. Exits: every **unfinished exit intent** is submitted again before anything else. An exit intent
   (a trend exit marked at the close, or an `entry_through_level` sale) is stored in the SIM state
   database when it is created and stays open until its sale fills, across session changes and
   restarts. For each, if any other order for the position is still working, cancel it, confirm
   the cancel and re-read the position; then submit the market sell.
4. Protection: place the OCO, with the stop and target from the close, for every open position
   that has no open exit intent.
5. Entries: submit the approved limit-on-open entries.

Recovery: an exit or protective order that is refused, or that cannot be placed because a bar is
missing, is retried on each following bar. A position left without an accepted OCO or a working
exit for longer than the protection deadline (phase2-4 §6.3) raises a PROTECTION halt and an
alert, and retries continue.

Halts block new entries only. Stops, targets and trend exits always run.

## Historical replay (descriptive, not a gate)

Before the SIM loop runs forward, the rule is replayed on daily bars over 2016-01-04 to the last
completed session, with the rules above on daily bars: entries at the open only when the slipped
open is at or below `L`, an entry fill through a level sold at the next open, stops and targets
checked against each day's open, low and high (stop first). The replay uses the backtest's cost
model at 10 bps a side, the same risk
manager with the R16 exemption above, and the `5k` profile with $5,000 starting equity. It
reports:

- the account's return, compound annual return and maximum drawdown;
- the number of trades and halts, and average gross exposure;
- the same numbers for buying 75% SPY and holding it.

No result of the replay can approve, reject or change this rule. It is there to check that the
bot behaves as specified and to show the owner what a market-exposure baseline looks like.

## What happens next

The SIM loop, scheduler, alerts and dashboard source are built in their own PRs (#213). A forward
SIM ledger then runs with its duration and pass rule fixed in a separate spec before it starts.
Paper orders need that ledger to pass and an owner decision. Live trading stays prohibited.

## Change log

- 2026-11-30, before merge and before any statistic (Codex pre-data review at 554670a,
  F-961..F-965): entries are ADR-019 limit-on-open orders at the risk cap, with the gateway
  prerequisite named; the §6.3 invalid-entry rule applies; the session-start order of work and
  recovery are defined; an undefined ATR on a held position keeps the stop and is recorded;
  `proposed_shares` and `rank` are defined.
- 2026-11-30, same (Codex re-review at c277bdc, F-966, F-967): unfinished exit intents persist
  across sessions and restarts and come before protection; the gateway prerequisite covers
  limit-price reservations and cold starts.
- 2026-11-30, same (Codex re-review at 1986add, F-968): the entry limit is also capped by the
  remaining gross capacity, priced in rank order, so filled entries cannot exceed the 75% ceiling.

## Labels

Price returns only (split-adjusted, no dividends), so the replay understates holding returns by
the ETFs' yields. Daily-bar decisions with 5-minute-bar fills in SIM. 2016-2026 was mostly a
rising market.
