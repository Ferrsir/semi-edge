# Strategy registry

Every strategy SEMI-EDGE has specified, in the order it was specified. Entries are never deleted.
A strategy that fails keeps its entry, its spec and its results document.

Statuses: `PROPOSED`, `IN DEVELOPMENT`, `FAILED`, `RESEARCH LEAD`, `HISTORICALLY VALIDATED`,
`FORWARD TESTING`, `PAPER CANDIDATE`, `RETIRED`, `SUPERSEDED`. No strategy may be marked validated on in-sample
results alone.

**Current state (2026-12-18): no strategy clears all of its required tests, and none is approved
for SIM or paper trading.** `dip_v1` passed its own holdout and then failed its replication.
Following the 2026-12-18 audit, all intraday OHLCV, ML meta-labeling, consensus peer-earnings, and
price-only collection tracks are archived under **EPIC 13** (Milestone #13). The active pre-registered
research proposals are `factor_etf_v1` (primary `$5k` baseline) and `factor_ranker_v2` (R&D challenger), both quarterly and PROPOSED in PR #288 / #280 with no returns computed; `factor_ranker_v1` is SUPERSEDED (pre-returns, never run).

Conventions for every entry below:

- Data is Alpaca SIP, split-adjusted, from the local cache (daily 2016-01-04..2026-11-13, 5-minute
  2024-11-13..2026-11-13). Universes are current lists, so every result is survivorship-biased.
  Backtests apply no earnings blackout and use price returns only.
- R is the trade result divided by the risk planned at the signal. Costs are per side.
- "Trades" and "mean R" come from the one-share signal study unless the entry says "$5,000 run",
  which is the portfolio replay with the `5k` risk profile.
- Numbers are copied from the results documents and `BOARD.md`; each entry names the command
  that reproduces them. Entries marked *(stack)* have their spec, engine and results on an open
  PR that is not yet on `main` (see `docs/recovery/PROJECT_RECOVERY_AUDIT.md` §2).
- Some dollar results were computed before the actual-fill risk caps (F-179, F-180). The affected
  figures are flagged. Signal-study R does not depend on position size. The one verdict that also
  needed a $5,000 result (dip_v1's holdout) was re-run with the cap and still passes; the other
  failures happened at signal-study gates.

## Summary

| Strategy | Horizon | Author | Status | Decisive result |
|---|---|---|---|---|
| momentum_v1 | daily swing | claude | RETIRED | Replaced by the day-trading decision (ADR-010); never had a pre-registered test |
| intraday_v1 | same day, 5-min | claude | FAILED | All nine $5,000 runs lose about 5% and halt |
| dip_v1 | 1-3 days | claude | FAILED | Passed its own holdout, failed the replication on unseen symbols |
| intraday_dip_v1 | same day, 5-min | claude | FAILED | Development, no variant qualifies |
| gap_reversal_v1 | same day, 5-min | claude | FAILED | Development, no variant qualifies |
| orb_inplay_v1 | same day, 5-min | claude | FAILED | Development, no variant qualifies |
| closing_momentum_v1 | same day, 5-min | codex | RETIRED | Spec closed unrun, superseded by v2 |
| closing_momentum_v2 | same day, 5-min | claude | FAILED | Development, all intervals below zero |
| skill_follow_v1 | same day to 3 days | claude | FAILED | 0 of 38 candidate-universe pairs qualify |
| swing_v1 (R3) | multi-day | claude | FAILED | Failed on 60 unseen non-tech stocks and on 60 unseen growth stocks |
| trend_v1 (T1, T2) | multi-week | claude | FAILED | Both fail on 60 unseen non-tech stocks |
| xtrend_v1 | monthly ETFs | claude | FAILED | G2/G3/G4 fail vs 60/40 and SPY (Sharpe 0.585 vs 0.769) |
| H1 (lead-lag) | 1-min pairs | claude | FAILED | 0/399 Romano-Wolf rejections in Stage B v2 |
| H5 (ML filter) | 5-min, 60m hold | claude | FAILED | Dev AUC 0.507–0.521; best -0.332R |
| H6 (ML filter) | multi-day | claude | FAILED | 436 < 1,000 fold-1 events; 0 models trained |
| H6b (ML rank) | multi-day | claude | FAILED | Dev AUC 0.482–0.523; top-3 negative all holds |
| H4b (ML dip) | 5-min to d+1 | claude | FAILED | Dev AUC 0.505; best -0.112R (32% unscorable) |
| core_exposure_v1 | daily ETFs | codex | BASELINE | Descriptive only: +18.01% (1.53% CAGR), halted 2018-10-18 vs 75% SPY +193.74% |
| pead_v1 | 20 sessions | claude | BLOCKED / EXPIRED | Acquisition window closed 2026-12-06 at 50/60 (#221/#237) |
| peer_earnings_v1 | 5 sessions | codex | BLOCKED / ARCHIVED | No PIT archive (#262); max 336 < 1,000 floor (#260) |
| price_collection | quarterly meta | codex | ABSTAINED / ARCHIVED | 0/32 folds eligible (max 216 < 1,000; 972 total over 10.8 yrs, #277) |
| factor_ranker_v1 | monthly US-GAAP | gemini / aurora | SUPERSEDED (pre-returns) | Never run; replaced by factor_etf_v1 / factor_ranker_v2 in PR #288 |
| factor_etf_v1 | quarterly ETFs | gemini / aurora | PROPOSED (PR #288) | Pre-returns; QUAL/VLUE/MTUM equal weight (S) or with SMA-200 SHY brake (T) |
| factor_ranker_v2 | quarterly US-GAAP | gemini / aurora | PROPOSED (PR #288) | Pre-returns; CbOP + EBIT/EV + MOM_12_7, sector-neutral, Top-30/hold-60 |

## Entries

### momentum_v1

- Hypothesis: daily cross-sectional momentum in semiconductors (`docs/specifications/momentum_v1.md`).
- Status: RETIRED (2026-11-14, ADR-010, owner decision to build a day-trading system).
- Result: one swing backtest, +3.4% (`semiedge backtest --source cache --start 2023-06-01 --end
  2026-11-13`). No pre-registered gate, no holdout, no baseline comparison. It is not evidence of
  an edge.

### intraday_v1

- Hypothesis: three long-only 5-minute setups (opening-range breakout to 11:30, prior-day-high
  breakout to 15:30, VWAP pullback 10:30-15:00), flat by 15:55 (`docs/specifications/intraday_v1.md`).
- Sample: 2024-12-16..2026-11-13, 16 semis. Costs 10, 20 and 30 bps. Three account models.
- Result, corrected for F-179 on 2026-11-28 (`semiedge backtest-intraday --start 2024-12-16 --end
  2026-11-13 --equity 5000 --risk-profile 5k`, report `2026-11-28-5k-ea13c96-f179`): 33 to 157
  trades per run, expectancy -0.39R to -1.12R, net -4.6% to -5.3%, every run hits the 5% drawdown
  halt. Before the correction the board reported the same range; five runs moved by at most $4.63.
- Status: FAILED. Decision: no edge at any tested cost.

### dip_v1 *(stack: #135, #178)*

- Hypothesis: buy semis on a short-term oversold close (S1: RSI(2) < 10) in an uptrend, hold up
  to 3 sessions (`docs/specifications/dip_v1.md`, revision 1.1, ADR-012).
- Development 2016-04-01..2024-12-31 on U16 at 20 bps: S1 +0.008R over 865 trades (95% CI
  -0.032..+0.049), baseline -0.039R; S1 selected. +0.046R at 10 bps.
- Holdout 2025-01-02..2026-11-13, run once: S1 +0.027R over 158 trades (CI -0.063..+0.116) vs
  baseline -0.018R. The gate also needed a positive $5,000 net at 20 bps: +$181 (+3.6%) as first
  reported, +$143 (+2.86%) with max drawdown -6.20% after the F-180 cap (re-run 2026-11-28 on
  data already read, `docs/recovery/evidence/2026-11-28.md`), halted 2026-10-14 either way. SMH
  +99% over the same period. PASS.
- Replication (`docs/specifications/dip_v1_replication.md`, `603958c`) on 64 symbols no earlier
  test read: 2016-2024 at 20 bps -0.019R over 3050 trades (FAIL; +0.021R at 10 bps); 2025-2026
  +0.084R over 664 (PASS); U80 $5,000 run at 20 bps -$103 with a halt (FAIL; +$439 at 10 bps).
- Void run kept on record: the first development run selected S1 on +0.70R from three SMCI trades
  on frozen delisting bars.
- Status: FAILED (replication). The dip condition beat its baseline in all four samples and is
  positive at 10 bps in all four, so the open question is real trading cost. Hypothesis H4 in
  `docs/research/LEAD_LAG_RESEARCH_PLAN.md` carries it forward as a new, separately registered test.

### intraday_dip_v1 *(stack: #139)*

- Hypothesis: same-day dip-buying on 5-minute bars (ADR-013).
- Development 2024-12-16..2025-12-31 at 20 bps: V1 -0.69R over 861, V2 -0.79R over 1461,
  baseline -0.88R (`semiedge backtest-intraday-dip --period development --equity 5000
  --risk-profile 5k`). Diagnostic at 0 bps: V1 -0.06R, V2 +0.01R, intervals include zero.
- Status: FAILED. Holdout (2026-01-02..2026-11-13) unused.

### gap_reversal_v1 *(stack: #144)*

- Hypothesis: buy a gap down of at least 1 daily ATR after a reclaim of VWAP (G1) or of the
  15-minute high (G2); half-gap target, day's-low stop, flat by 15:55 (ADR-014). The idea came
  from inspecting 2026-10-26..2026-11-13, which is excluded from both periods.
- Development 2024-12-16..2025-12-31 at 20 bps: G1 -0.249R over 83 (CI -0.504..+0.019), G2
  -0.060R over 37 (CI -0.269..+0.140), baseline -0.608R (`semiedge backtest-gap-reversal --period
  development --equity 5000 --risk-profile 5k`). $5,000 run G1 -$207 (halted), G2 -$22; these
  predate the F-180 cap.
- Status: FAILED. Holdout unused.

### orb_inplay_v1 *(stack: #160)*

- Hypothesis: 5-minute opening-range breakout in stocks in play, after Zarattini, Barbon and Aziz
  (2024), long-only (ADR-015).
- Development 2026-01-02..2026-06-30 at 10 bps: O1 -0.22R over 434, O2 -0.03R over 434, baseline
  -0.31R (`semiedge backtest-orb-inplay --period development --equity 5000 --risk-profile 5k`).
- Status: FAILED. Holdout (2026-07-01..2026-10-23) unused.

### closing_momentum_v1

- Hypothesis: first-half-hour return continues into the close (Codex, #149, PR #150).
- Status: RETIRED without a run. Claude review found F-181 (a one-bar stop dominated by costs) and
  F-182 (periods inconsistent with ADR-015). v2 applied both fixes.

### closing_momentum_v2 *(stack: #170)*

- Development 2026-01-02..2026-06-30 at 10 bps: M1 -0.177R over 847, M2 -0.174R over 527,
  baseline -0.114R; every interval below zero, also at 5 bps (`semiedge backtest-closing-momentum
  --period development --equity 5000 --risk-profile 5k`).
- Status: FAILED. Holdout unused. After this sixth same-day failure the lead stopped searching the
  same 5-minute bars, because further tests on them would be data mining.

### skill_follow_v1 *(stack: #178)*

- Hypothesis: 19 rules re-implemented from the `day-trader-skill` documentation plus the owner's
  sector-follow idea, on U16 and on U80 (U16 plus 64 tech names), ADR-017. The sector-follow rules
  were B1 (laggard) and B2 (leader): at 10:00, if the sector index is up at least 0.5% from the
  prior close, buy stocks below (B1) or above (B2) the index return, hold to 15:55, stop 0.5 ATR.
- Development 2024-12-16..2026-06-30 at 10 bps (`semiedge backtest-skill-follow --period
  development`): no pair qualifies. Skill ORB -0.228R over 3629 (U16), -0.218R over 17480 (U80);
  B1 -0.035R, B2 -0.057R on U16. Some rules had positive development means without meeting
  every gate, among them A4 (ORB after oversold) on U16, +0.525R over 74; D4 (oversold) on U80,
  +0.070R over 1026, but -0.013R on 2016-2024; and the three-session follow rules S6 and S7 on U80,
  +0.060R and +0.067R, both negative on 2016-2024.
- Status: FAILED. Holdout unused. The lead-lag plan states how its hypotheses differ from B1/B2.

### swing_v1 *(stack: #182)*

- Hypothesis: three dip rules and two trend rules on daily bars, any holding period, with Monte
  Carlo gates (ADR-018).
- Development U80 2016-04-01..2024-12-31 at 10 bps (`semiedge backtest-swing --sample development
  --equity 5000 --risk-profile 5k`): R3 (three down closes in an uptrend) selected, +0.026R over
  7321 (CI +0.016..+0.037), edge over baseline +0.024R, $5,000 +25.1%, max drawdown -14.4%, 91.7%
  of account paths positive. QQQ buy-and-hold +363% over the period.
- Confirmation, run once each: U80 holdout 2025-01-02..2026-10-23 +0.034R over 1956, +10.6%, max
  drawdown -3.8% (PASS); X60 non-tech -0.010R over 6673, -7.3% (FAIL); Y60 growth
  (`docs/specifications/swing_v1_y60.md`) +0.010R over 5236, +0.7%, 54.5% of paths positive (FAIL).
- Status: FAILED. The dip rules are closed as a swing family.

### trend_v1 *(stack: #182)*

- Hypothesis: T1 weekly rotation into the three highest-momentum stocks, T2 100-day closing high,
  each against a random-entry null (`docs/specifications/trend_v1.md`, `9c3d307`).
- T1: U80 holdout +0.903R over 58, edge over null +0.529R (CI -0.128..+1.335), $5,000 +13.9%;
  X60 edge -0.111R (FAIL); Y60 edge +0.301R (CI +0.056..+0.614), +88.3%.
- T2: U80 holdout edge +0.175R (CI -0.097..+0.489); X60 edge -0.092R (FAIL); Y60 edge +0.207R.
- Status: FAILED (both fail on X60). T1's account was positive on every sample, with 10-29% of the
  account invested; it behaves like market exposure with a trend filter and earned a fraction of
  the index. A forward SIM ledger for frozen T1 exists (`semiedge forward-trend`,
  `docs/specifications/trend_v1_forward.md`); running it needs an owner decision, and it would be a
  record of a failed rule, not a forward test of a validated one.

### xtrend_v1: monthly cross-asset trend (ETFs)

- Exception to this registry's data conventions: dividend-adjusted (`adjustment=all`) Alpaca SIP
  daily bars of 10 ETFs and SHY, so returns include distributions; data to 2026-11-27.
- Spec `docs/specifications/xtrend_v1.md` (#196, #197), frozen before its data; one rule, one run.
  Command (at `97d839a`): `python -m semiedge.research.run_xtrend --data-dir data --output
  data/reports/xtrend/run-97d839a`; report SHA-256 `7deb55a9...`.
- 2017-02 to 2026-11, 118 months, 5 bps per side; drawdowns on month-end equity:

  | | Annual | Sharpe vs cash | Max DD |
  |---|---|---|---|
  | xtrend_v1 | 8.37% | 0.585 | -18.9% |
  | 60/40 (B1) | 9.15% | 0.769 | -20.4% |
  | SPY (B2) | 14.22% | 0.827 | -23.9% |
  | Equal weight (B3) | 8.96% | 0.685 | -21.0% |
  | Cash (SHY) | 1.80% | — | -5.4% |

- Gates: G1 pass, G2 fail, G3 fail (limit -14.4%), G4 fail (10 bps: 8.06%, 0.561, -19.2%),
  G5 pass (5.85%). Status: **FAILED**.
- Annual returns: 2017 (from Feb) +19.5%, 2018 -10.6%, 2019 +7.8%, 2020 +15.1%, 2021 +17.1%,
  2022 -9.6%, 2023 +9.3%, 2024 +16.2%, 2025 +26.4%, 2026 (to 27 Nov) -2.1%.
- Months each symbol was held (of 118, once per month per symbol): QQQ 74, GLD 50, SPY 37,
  EEM 37, DBC 36, IWM 33, VNQ 25, EFA 22, TLT 17, SHY 10, IEF 5.
- Turnover 5.67 a year; Sharpe difference with 60/40 -0.18 (descriptive 90% interval
  -0.59..+0.31); minimum track record 101 months against 118 available.
- Account view (caps, not exposure held): `5k` 6.35% a year, max DD -14.5%; default 1.31%,
  max DD -3.0%. Full detail: `docs/results/xtrend_v1.md`.

### H5: machine-learning filter on intraday semiconductor triggers

- Spec `docs/specifications/h5_ml_filter.md` (#199, #200, #201, #202). D = 2019-2022 1-minute bars.
- 9,415 triggers (8,485 scorable). Walk-forward AUC 0.513 / 0.507 / 0.521; unfiltered mean R
  -0.368 (win rate 39.2%); best threshold 0.50: 966 accepted, mean R -0.332.
- Status: **FAILED in development** (no threshold with 300 accepted events and mean R > 0). V not
  fetched; its 1-minute bars stay unread (its daily bars were read earlier). Results:
  `docs/results/h5_ml_filter.md`.

### H6: machine-learning filter for multi-day holds on 60 unseen stocks

- Spec `docs/specifications/h6_ml_multiday.md` (#203, #204, #205, #207); daily bars 2016-2022.
- The trigger fired 910 times; the first fold had 436 labeled events, below the 1,000-event
  minimum, so all three holds (1, 3, 5 sessions) failed before any model was trained.
- Status: **FAILED in development (too few events)**. No performance statistic exists; the test
  block was not used. Results: `docs/results/h6_ml_multiday.md`.

## Proposed

### pead_v1: post-earnings drift on U60H, 2023-2026 only

- Spec `docs/specifications/pead_v1.md` (#221). Long after a positive EPS surprise confirmed by a
  positive market-adjusted announcement-day return; hold 20 sessions; one test on 2023-01-03 to
  2026-11-27 (owner: judge strategies on today's market), no development block, rule from the
  literature. Earnings history from Alpha Vantage `EARNINGS`, fetched after the spec merges.
- Status: **BLOCKED / EXPIRED** (2026-12-06). Frozen acquisition window (2026-11-30..2026-12-06)
  stopped at 50/60 accepted responses after the Dec 4 `MCK` `vendor_message` refusal
  (`docs/research/evidence/pead-acquisition-2026-12-04.md`); issues #221/#237/#258 archived.
  No Dec 5 or Dec 6 attempt is recorded in the repo evidence (the last evidence file is Dec 4) or in
  the #237 comments; the window lapsed at 50/60 and #237 was closed as expired on 2026-12-19.
  `SUE` is not carried into the successors: `factor_ranker_v2` dropped it.

### core_exposure_v1: market-exposure baseline for the SIM bot (SPY, QQQ, IWM)

- Spec `docs/specifications/core_exposure_v1.md` (#213). Long each ETF while its close is above
  its 200-day average, 3-ATR trailing stop, `5k` profile. A baseline for building the bot, not a
  claimed edge; its historical replay is descriptive and has no pass gate.
- Replay (`docs/results/core_exposure_v1.md`, #239, 2016-01-04..2026-12-02, `9852c62`, report SHA-256
  `25994eda...`): ending equity `$5,900.33` (`+18.01%`, `1.53% CAGR`, max DD `-5.69%`, 57 trades,
  avg gross `11.29%`) vs. buy 75% SPY `$14,687.05` (`+193.74%`, `10.40% CAGR`). Hit 11 daily-loss
  halts and latched the 5% drawdown halt on **2018-10-18** (no entries for 8 years). Note: P1
  intrabar lookahead in `core_exposure.py:90-147` is tracked in #281.
- Status: **BASELINE (descriptive, no alpha gate)**.

### peer_earnings_v1: U16 peer earnings read-through

- Spec `docs/specifications/peer_earnings_v1.md` (#248/#250/#262/#264/#266/#268/#271). 28 directed
  U16 pairs, 5-session hold. Infrastructure merged, zero historical returns computed.
- Status: **BLOCKED / ARCHIVED** (2026-12-18, #260/#262 closed). No affordable point-in-time
  pre-announcement consensus archive exists, and theoretical max `28×4×3 = 336` rows falls below
  the frozen 1,000-row fitter floor (`docs/research/evidence/peer-snapshot-audit-2026-12-04.md`).

### price_collection: pooled logistic meta-filter (core + dip + trend)

- Protocol `docs/specifications/price_collection_prerequisites_v1.md` (#255/#274/#275/#277).
  `8,253` raw triggers yielded `972` completed native outcomes over 10.8 years (`294` core + `424`
  dip + `254` trend). `0/32` quarterly rolling folds cleared the frozen 1,000-row training floor
  (max included pool `216`; `docs/research/evidence/price-collection-coverage-275.md`).
- Status: **ABSTAINED / ARCHIVED** (2026-12-18, #257 closed; no model fitted).

### factor_ranker_v1: equal-weight US-GAAP fundamental + momentum linear ranker

- Spec `docs/specifications/factor_ranker_v1.md` (PR #288 / #280), retained verbatim as an audit
  trail. Monthly; Arm A (`GP/A`, `MOM_12_1`, split-adjusted `SUE`) and Arm B (semi sub-sleeve).
- Status: **SUPERSEDED (pre-returns, never run)** on 2026-12-19, before any return statistic, by
  `factor_etf_v1` and `factor_ranker_v2`.

### factor_etf_v1: low-cost multi-factor ETF baseline (primary `$5k`)

- Spec `docs/specifications/factor_etf_v1.md` (PR #288 / #280). Quarterly decide-at-close,
  fill-next-open. Variant S: `1/3` each QUAL, VLUE, MTUM; Variant T: the same with each sleeve routed
  to SHY when below its 200-day average. Comparators SPY, 60/40 SPY/IEF, SHY; two variants only.
- Status: **PROPOSED (PR #288 open, pre-returns; skeleton #291, no result)**. Paper deployment is
  blocked on an owner risk-profile decision (#286): the needed profile exceeds `limits.py` ceilings.

### factor_ranker_v2: sector-neutral US-GAAP single-stock R&D challenger

- Spec `docs/specifications/factor_ranker_v2.md` (PR #288 / #280). Quarterly; equal-weight `CbOP`,
  `EBIT/EV`, `MOM_12_7` z-scores (MAD-winsorized, within SIC group), Top-30 with a hold-to-60 buffer.
  Must beat `factor_etf_v1` net of costs; survivorship-biased free data makes it a falsification
  screen only.
- Status: **PROPOSED (PR #288 open, pre-returns; skeleton #291, no result)**. Anything other than a
  Screening PASS means archive and no Sharadar purchase.

The lead-lag program (`docs/research/LEAD_LAG_RESEARCH_PLAN.md`) adds H1 to H4.

### H1: minute-level lead-lag (1,632 tests)

- Data: 1-minute SIP bars, 2019-2022 (block D), 20 symbols, hashed manifest.
- Stage B (decision version v2): 399 of 1,632 tests fitted, 0 rejected by Romano-Wolf at 5%.
- Status: **FAILED** (null result). Stage C and V not run; V's bars not fetched. Details and
  commands: `docs/research/LEAD_LAG_RESEARCH_RESULTS.md`.

### H6b: daily machine-learning ranking with multi-day holds (U60H)

- Spec `docs/specifications/h6b_ml_ranking.md` (#209, #210, #211). The same question as H6 on the
  same universe, redesigned after H6's design failure (informed by H6's event counts only).
- 102,060 eligible stock-days; fold AUCs 0.482-0.523; on 2019-2022 out-of-fold predictions, the
  top-3 picks' mean R (vs SPY, after costs, volatility-scaled) -0.083 / -0.073 / -0.049 for 1 / 3
  / 5 sessions, against -0.136 / -0.077 / -0.057 for all ok stock-days of those years.
- Status: **FAILED in development** (no hold's picks above 0). Results:
  `docs/results/h6b_ml_ranking.md`.

### H4b: machine-learning filter for intraday dips, held to the next session (D, V)

- Spec `docs/specifications/h4b_ml_dip.md` (#215, #216). A minute-scale form of H4 (oversold
  recovery with a sector turn) and the mirror of H5: buy sharp 5-minute drops below VWAP, with
  sector behaviour as model inputs, a stop, a target and a hold to `close - 5 min` of the next
  session. Development gate: pooled out-of-fold AUC at least 0.55 and positive mean R.
- Prior exposure: D's 1-minute bars were read by H1 and H5; H5's up-jump results were known and
  shaped the design. Two counts on D (no outcomes) chose the intraday trigger over the daily one:
  `docs/research/evidence/h4b-feasibility.md`. V's 1-minute bars are unread.
- Development run at `8307d24` (#217): 10,317 triggers, 5,610 scorable out-of-fold; pooled
  out-of-fold AUC 0.505 (folds 0.489 / 0.500 / 0.525); best pooled mean R -0.112 (73 events at
  0.65), -0.365 at 0.50; unfiltered mean R -0.394.
- Status: **FAILED in development** (D1 and D2). V not fetched. Results:
  `docs/results/h4b_ml_dip.md`.

H2 to H4 remain `PROPOSED`. H2 can now be confirmed only on forward data (its spec was not
committed before the Stage A report was opened). H3 and H4 can still be confirmed on V if their specs are committed first:
no test has read V's 1-minute bars, though earlier strategies read its daily outcomes.
