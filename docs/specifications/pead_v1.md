# Specification: `pead_v1`, post-earnings drift on 60 large caps in today's market

Status: **PROPOSED 2026-11-30 (#221), before any earnings history has been fetched and before
any daily bar of 2023-2026 for these stocks has been read.** Every rule below is fixed by the
commit that merges this file (ground rule 3). A later change needs a dated change-log entry, a
reason, and results under both versions.

## Why this test exists

Sixteen price-pattern and machine-learning hypotheses have failed (H1, H5, H6, H6b, H4b and the
earlier daily and intraday strategies). This test uses information that is not a price pattern:
company earnings. Post-earnings-announcement drift is one of the best-documented effects in
finance (Ball and Brown 1968; Bernard and Thomas 1989; Chan, Jegadeesh and Lakonishok 1996). After
good earnings news that the market confirms on the announcement day, prices have tended to keep
drifting up for weeks. Later studies report that the effect has weakened in large caps, so a
failure here is a real possibility.

The owner decided (2026-11-30) that a strategy is judged only on today's market: "i just want to
know how these strategys work in todays market from 2023/4-2026". This spec therefore has **one
test, on 2023-01-03 to 2026-11-27**, and **no development block**: the rule is fixed from the
literature, with no parameter chosen on any data.

## Disclosure

- **Universe U60H** (`config/h6/universe.yaml`): 60 US large caps chosen 2026-11-30 for H6, which
  this project had never traded. Their daily bars for 2016-2022 were read by H6 and H6b (both
  FAILED in development). Their **2023-2026 daily bars were fetched with that cache, but no test
  has read their returns**: H6 and H6b stopped before their validation block. Only data-quality
  counts (missing sessions, invalid and placeholder bars, all zero) were computed over 2016-2026,
  in `docs/research/evidence/h6-validation.md`. They are chosen from today's
  large caps, so results are survivorship-biased.
- **SPY** daily bars for 2023-2026 have been read by earlier tests (benchmark and `xtrend_v1`).
- **No earnings history has been fetched.** It is fetched after this spec merges, from Alpha
  Vantage `EARNINGS` (an owner-approved vendor, #20). It is not point-in-time: reported dates,
  times and EPS figures may have been revised since the announcement. The consensus estimate is
  Alpha Vantage's.
- The holding period (20 sessions) and the signal (positive surprise and positive reaction) are
  standard choices from the literature, made here without looking at any outcome.

## Data

- Daily bars: the U60H Alpaca SIP split-adjusted daily cache in `data/h6` (fetched with H6,
  validated in `docs/research/evidence/h6-validation.md`), and SPY from the same cache, for
  2022-12-01 to 2026-11-27 on the XNYS calendar.
- Earnings: for each U60H symbol, Alpha Vantage `EARNINGS` `quarterlyEarnings` rows with
  `reportedDate`, `reportTime`, `reportedEPS` and `estimatedEPS`. The raw responses are stored with
  their SHA-256 and fetch time, and a validation report is committed **before** any return is
  computed.

## Events

Each quarterly row with `reportedDate` from 2022-12-01 on is a candidate. Its **reaction session
`a`**:

- `reportTime` = `pre-market`: `a` is `reportedDate` if it is a session, else the next session;
- `reportTime` = `post-market`: `a` is the first session after `reportedDate`;
- any other or missing `reportTime`: **excluded** (counted as `no_time`).

An event is in the test if `a` is between 2023-01-03 and 2026-11-27. Duplicate rows for the same
symbol and `a` are excluded and counted.

## Signal (long only, decided at the close of `a`)

With `C` the close, `S` SPY's close, and `a - 1` the session before `a`:

- **reaction** `EAR = ln(C_a / C_(a-1)) - ln(S_a / S_(a-1))`;
- **surprise** = `reportedEPS - estimatedEPS`, both numeric (anything else: `no_surprise`,
  excluded and counted).

**Signal event:** surprise > 0 and EAR > 0.

## Trade and outcome

- **Entry** at the open `O` of session `a + 1`; **exit** at the close of session `a + 20`.
- **Market-adjusted return** `r = ln(C_(a+20) / O_(a+1)) - ln(S_(a+20) / SO_(a+1)) - 2c`, with
  `SO` SPY's open, and `c` = 10 bps per side (decision) or 20 bps (stress).
- Also reported, not a gate: the raw return `ln(C_(a+20) / O_(a+1)) - 2c`.
- **Status, the first that applies:** **incomplete** if session `a + 20` is after 2026-11-27;
  **unscorable** if any of the needed bars (stock or SPY, sessions `a - 1` to `a + 20`) is missing;
  else **ok**. Incomplete events are left out and counted.
- Every event is scored on its own, and holds may overlap.

## Gates (all on ok events, decision cost unless named)

- **G1:** at least 150 ok signal events.
- **G2:** mean `r` of signal events above 0, and its one-sided 90% lower bound above 0. The bound
  comes from a moving-block bootstrap over the test sessions in calendar order:
  - each event belongs to its reaction session `a`;
  - blocks are 20 sessions, with starts drawn uniformly over the `N - 19` possible;
  - each draw takes `ceil(N / 20)` blocks, cut to `N` sessions;
  - the statistic is the pooled mean per draw (0 if no event);
  - 10,000 draws with `numpy.random.default_rng(20261130)`;
  - the bound is the 10th percentile, with linear interpolation.
- **G3:** mean `r` of signal events above the mean `r` of all ok events (every surprise and
  reaction), so the signal adds something beyond "an earnings report happened".
- **G4:** mean `r` of signal events at the stress cost above 0.
- **G5:** rank sessions by the summed `r` of the signal events whose reaction session they are,
  with zero sums included and ties going to the earlier date. With the top five removed, the mean
  `r` of the remaining signal events is above 0.
- **G6:** mean `r` of signal events above 0 in at least three of the four calendar years 2023,
  2024, 2025 and 2026 (by reaction session), so the result is not one year's luck.
- **G7:** at most 5% of signal events are unscorable (incomplete events are left out).

`pead_v1` passes only if G1 to G7 all hold.

## Also reported (not gates)

- Counts at every exclusion step: `no_time`, `no_surprise`, duplicates, unscorable, incomplete.
- Means, medians and win rates of `r` and the raw return, for signal and all events, overall, by
  year and by symbol.
- The signal events' mean `r` at holds of 5, 10 and 60 sessions (descriptive only; the gate is 20).
- A $5,000 account replay under the `5k` profile, at most 3 positions, entries in order of EAR,
  descriptive only.

## If it passes / if it fails

- **Pass:** a strategy spec for the bot with stops sized by the risk manager, under the unchanged
  `5k` profile, then a frozen forward SIM ledger with its pass rule fixed first. Paper orders come
  only after that and an owner decision.
- **Fail:** recorded with every number above, and nothing is changed to rescue it. 2023-2026 for
  U60H is then spent for earnings tests.

Live trading stays prohibited.
