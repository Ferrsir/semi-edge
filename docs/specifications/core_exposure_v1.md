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

At the close of `t`, for each eligible symbol with no open position and no pending order: propose
a long entry, a market order for the first 5-minute bar of session `t + 1` (the SIM fills it at
that bar's open plus slippage). Levels sent to the risk manager:

- `entry_reference = C_t`;
- `stop = C_t - 3 * ATR14_t`;
- `target = C_t + 10 * ATR14_t`. This far target exists because the risk manager (R07) and the
  OCO protection require one. Reaching it is an ordinary exit.

The risk manager sizes and approves every entry under the unchanged `5k` profile
(`config/risk_5k.yaml`): 1% of equity at risk, at most 25% of equity per position, 75% gross,
3 positions, daily-loss and drawdown halts. On a $5,000 account the 25% cap usually binds, so each
position is about $1,250. Proposals are made in the fixed order SPY, QQQ, IWM.

## Protection and exits

- After an entry fills, an OCO (stop and target) protects it. SIM orders are `day` orders, so the
  OCO is placed again at the start of every session while the position is open.
- **Trailing stop:** after each close `t` with an open position, the stop becomes
  `max(previous stop, C_t - 3 * ATR14_t)`. It never moves down. The target stays fixed.
- **Trend exit:** if `C_t <= SMA200_t` (or either is undefined), the position is sold with a
  market order on the first 5-minute bar of `t + 1`, and its OCO is cancelled first.
- Stop and target fills follow the SIM gateway's rules (gap-through fills at the open, stop
  first on a tie).
- After any exit, the symbol can be entered again on a later close by the entry rule.

Halts block new entries only. Stops, targets and trend exits always run.

## Historical replay (descriptive, not a gate)

Before the SIM loop runs forward, the rule is replayed on daily bars over 2016-01-04 to the last
completed session. The replay uses the backtest's cost model at 10 bps a side, the same risk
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

## Labels

Price returns only (split-adjusted, no dividends), so the replay understates holding returns by
the ETFs' yields. Daily-bar decisions with 5-minute-bar fills in SIM. 2016-2026 was mostly a
rising market.
