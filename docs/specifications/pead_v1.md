# Specification: `pead_v1`, post-earnings drift on 60 large caps in today's market

Status: **PROPOSED 2026-11-30 (#221), before any earnings history has been fetched and before
any 2023-2026 return of these stocks has been computed or inspected.** Every rule below is fixed by the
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

**Daily bars.** The U60H Alpaca SIP split-adjusted daily cache in `data/h6` (fetched with H6,
validated in `docs/research/evidence/h6-validation.md`) and SPY from the same cache, for
2022-12-01 to 2026-11-27 on the XNYS calendar, with H6's validation dispositions (`h6.clean`):

- off-calendar rows are dropped;
- every row of a duplicated date is dropped;
- placeholder bars and invalid bars (non-finite or non-positive prices, negative or non-finite
  volume, or a high/low that does not contain the open and close) are dropped.

A session left without a bar is **missing**. The cache's file hashes must equal those in the H6
validation report.

**Earnings history.** One Alpha Vantage `EARNINGS` request per U60H symbol.

- **Accepted response:** the first response that is valid JSON, has `symbol` equal to the
  requested symbol, and has a `quarterlyEarnings` list (possibly empty).
  - An error, rate-limit or information message, a non-200 status or malformed JSON is a
    **failed request**.
  - An accepted response is stored as raw bytes with its SHA-256 and fetch time, and is never
    re-fetched or replaced.
  - A valid empty list is a symbol with no events, which is counted. It is not a failure.
- **Acquisition schedule (fixed, outcome-independent):** the acquisition window is the first fetch
  day and the 6 calendar days after it. On each of those days, one run requests every symbol
  still without an accepted response, in universe order, up to 25 requests, stopping early on a
  rate-limit or information message. The tool refuses to run after the window. The owner cannot
  stop early or extend it; acquisition ends when every symbol is accepted or the window closes.
- **Source-unavailable symbols:** those still without an accepted response when acquisition ends.
  They are listed. If more than 6 (10% of U60H) are unavailable, the test does not run, with a
  FAILED-input verdict.
- **Before any return is computed,** an earnings validation report is committed:
  - per-symbol hashes and fetch times;
  - row counts;
  - every exclusion below that needs no price.

  The engine refuses to run unless the files match those hashes.
- **Rows.**
  - A row is **malformed** (excluded and counted) if `reportedDate` is not a valid ISO date or
    `fiscalDateEnding` is missing.
  - `reportedEPS` and `estimatedEPS` must parse as finite numbers. Anything else, including
    "None", infinity and NaN, makes the row `no_surprise`.
- These vendor records are not point-in-time. A pass therefore shows an association with
  Alpha Vantage's present records, not that the same figures were available at the close of `a`.

## Events

Each quarterly row with `reportedDate` from 2022-12-01 on is a candidate. Its **reaction session
`a`**:

- `reportTime` = `pre-market`: `a` is `reportedDate` if it is a session, else the next session;
- `reportTime` = `post-market`: `a` is the first session after `reportedDate`;
- any other or missing `reportTime`: **excluded** (counted as `no_time`).

An event is in the test if `a` is between 2023-01-03 and 2026-11-27.

**Duplicates,** checked after the reaction session is mapped and before any EPS check:

- if a symbol has more than one row for the same `fiscalDateEnding`, every one of them is excluded;
- if more than one remaining row of a symbol maps to the same `a`, every one of them is excluded.

Both are counted. No row survives a collision.

## Signal (long only, decided at the close of `a`)

With `C` the close, `S` SPY's close, and `a - 1` the session before `a`. **Order of exclusions:**
`no_time`, then duplicates, then the test window, then `no_surprise`, then **no_reaction**: an
event with a valid surprise whose stock or SPY bar is missing at `a - 1` or `a`. A `no_reaction`
event is excluded before the signal and counted.

- **reaction** `EAR = ln(C_a / C_(a-1)) - ln(S_a / S_(a-1))`;
- **surprise** = `reportedEPS - estimatedEPS`, both numeric (anything else: `no_surprise`,
  excluded and counted).

**Signal event:** surprise > 0 and EAR > 0.

## Trade and outcome

- **Entry** at the open `O` of session `a + 1`; **exit** at the close of session `a + 20`.
- **Market-adjusted return** `r = ln(C_(a+20) / O_(a+1)) - ln(S_(a+20) / SO_(a+1)) - 2c`, with
  `SO` SPY's open, and `c` = 10 bps per side (decision) or 20 bps (stress).
- Also reported, not a gate: the stock's own return `ln(C_(a+20) / O_(a+1)) - 2c`.
- All returns are **price returns** from split-adjusted bars, without dividends, for both the
  stock and SPY, and are labelled that way in every output.
- **Status of an event with a defined signal, the first that applies:**
  - **incomplete** if session `a + 20` is after 2026-11-27;
  - **unscorable** if the stock or SPY is missing at any session from `a + 1` to `a + 20`;
  - else **ok**.

  Incomplete events are left out and counted. A signal decided at `a` stays a signal event
  whatever its status.
- Every event is scored on its own, and holds may overlap.

## Gates (decision cost unless named; G1 to G6 on ok events)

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
- **G7:** data coverage:
  - (a) unscorable signal events are at most 5% of signal events that are not incomplete;
  - (b) `no_reaction` events are at most 5% of the timed, non-duplicate, in-window events with a
    valid surprise. That population is the one `no_reaction` is drawn from, after the order
    above.

`pead_v1` passes only if G1 to G7 all hold.

## Also reported (not gates)

- Counts at every exclusion step: `no_time`, `no_surprise`, duplicates, unscorable, incomplete.
- Counts of source-unavailable symbols, symbols with no events, malformed rows and
  `no_reaction` events.
- Means, medians and win rates of `r` and the stock's own return, for signal and all ok events,
  overall, by year and by symbol.
- No other holding period and no account replay. Either would need its own frozen spec.

## Change log

- 2026-11-30, before merge, before earnings acquisition and before any U60H 2023-2026 return
  was computed or inspected (Codex pre-data review at 9a3ce01, F-1041..F-1048):
  - `no_reaction` is a separate category, signal membership is fixed at `a`, and G7's numerators
    and denominators are defined;
  - H6's bar dispositions are adopted; EPS values must be finite; source failures,
    source-unavailable symbols and empty histories are distinguished;
  - duplicate handling is fixed (every colliding row is removed);
  - earnings acceptance is first-valid-and-frozen with committed hashes, and a pass is limited to
    an association with revised vendor records;
  - the account replay and the extra holding periods are removed;
  - the exposure claim is narrowed;
  - price-return labels are required.

- 2026-11-30, same (Codex re-review at c0ffd89, F-1049..F-1051): the exclusion order puts
  `no_surprise` before `no_reaction`, and G7(b) uses that population; the acquisition schedule is
  a fixed 7-day window that the tool enforces; the change-log claim is narrowed.

## If it passes / if it fails

- **Pass:** a strategy spec for the bot with stops sized by the risk manager, under the unchanged
  `5k` profile, then a frozen forward SIM ledger with its pass rule fixed first. Paper orders come
  only after that and an owner decision.
- **Fail:** recorded with every number above, and nothing is changed to rescue it. 2023-2026 for
  U60H is then spent for earnings tests.

Live trading stays prohibited.
