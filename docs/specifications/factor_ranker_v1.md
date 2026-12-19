# Specification: `factor_ranker_v1` (US-GAAP Equity Factor Ranker)

> **SUPERSEDED 2026-12-19 (BEFORE ANY RETURN STATISTIC; SEC EDGAR fundamentals were inspected for tag mapping only):** Retained verbatim as audit trail
> per ground rule 3. Deep empirical research flagged three fatal defects prior to implementation:
> (1) `SUE`/PEAD in large/mid-cap `10-Q/10-K` monthly rebalances is triple-killed (post-2006 decay,
> SRW vs consensus penalty, 16–30 day lag), (2) `SemiCycle` mixes balance-sheet stock with
> quarterly flow and inverts at semi cycle turns (e.g., `MU` FY26 `+40.9 pp` GM while the stock fell
> `~56%` — an anecdotal price observation, not a strategy result), and (3) `Arm B` (`Top-8` US semis) has `~1.4–2.4` effective bets, unneutralized
> M&A-goodwill distortion, and a SIC allowlist mismatch.
> **Replaced by:** [`factor_etf_v1.md`](factor_etf_v1.md) (primary `$5k` baseline) and
> [`factor_ranker_v2.md`](factor_ranker_v2.md) (single-arm R&D stock challenger).

Status: **SUPERSEDED 2026-12-19 (never run; pre-returns).** Frozen before any `factor_ranker_v1` score or return
statistic is computed (ground rule 3). No parameter sweeps; any later change requires a dated
change-log entry, rationale, and results under both versions.

## 1. Role & Disclosures

- **Screening test only.** This run screens whether a simple, fixed-weight fundamental + momentum
  ranker clears a low-cost hurdle before purchasing Sharadar (`$499/yr`, `1998–2026`) for
  confirmatory testing. Passing here justifies Sharadar; it does **not** authorize live or paper edge claims.
- **Survivorship bias (explicit).** Alpaca Free (`2016–2026`) omits many delisted, acquired, and
  bankrupt tickers. Estimated returns are upward-biased in level; `Top-K - UnivEW` partially cancels
  survivorship bias but cannot remove it. Confirmatory promotion requires point-in-time Sharadar data.
- **Filing scope.** US-GAAP `10-K`/`10-Q` filers only (`form IN ('10-K', '10-Q', '10-K/A', '10-Q/A')`,
  `version.startswith('us-gaap/')`). Foreign ADRs (`20-F`/`6-K`, incl. `TSM, ASML, STM, ARM, UMC, ASX, GFS`),
  Financials/REITs (`SIC 6000–6999`, incl. `MSTR` at `6199`), payments (`V, MA, PYPL` at `SIC 7389`),
  and pending cash M&A targets (`SLAB, SYNA, VECO, BILL, NSC`) are excluded because `GP/A` is undefined
  or merger-arbitrage pricing dominates. See `docs/research/factor_universe_2026.md` and
  `docs/research/sec_edgar_tag_mapping.md`.
- **Multiple testing.** Arm A and Arm B are **two** pre-registered trials in
  `docs/research/STRATEGY_REGISTRY.md` (`#trials += 2`). Broad historical market episodes (`2020`,
  `2022`, AI rally) are public knowledge; results are labelled **screening evidence**, not OOS.

## 2. Data & As-Of Clock

- **Equities & ETFs (Alpaca SIP, regular session, `2016-01-04` onward):**
  - `adjustment=all` for total returns, `MOM_12_1`, benchmarks (`SPY`, `QQQ`, `SMH`, `SOXX`), and
    cash (`SHY`).
  - `adjustment=raw` strictly for price and dollar-volume eligibility checks (never for returns).
  - Fetch writes a SHA-256 manifest (source, feed, adjustment, symbols, date range, timestamp, row
    counts). Validation fails closed on non-finite/non-positive OHLC, `placeholder_mask` hits, or
    missing XNYS sessions on benchmark/cash symbols.
- **SEC EDGAR bulk zips (`2014q1+`, FSDS `sub.txt`/`num.txt`/`tag.txt`):**
  - Pre-2016 zips seed the `4–8` prior YoY EPS diffs required by `SUE` at the first rebalance.
  - Strictly point-in-time: keep `segments == ''` and `coreg == ''`, `uom IN ('USD', 'shares')`
    (FSDS stores EPS as `uom='USD'`, not `'USD/shares'`), resolve tags per `(cik, ddate, qtrs)`
    using `docs/research/sec_edgar_tag_mapping.md` (banning decoy tags such as
    `CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization` and `CommonStockSharesIssued`),
    and deduplicate via `ORDER BY filed ASC, accepted ASC, adsh ASC` keeping the **first** filing
    with `filed_date < rebalance_close_date` (do not trust `prevrpt=1`; minimum 1-session buffer).
  - Support explicit reorg CIK alias bridging (e.g., `SYY`: `0002134688` ← `0000096021`).
  - Max filing staleness: `rebalance_close_date - latest_filed_date <= 180` calendar days.
- **ALFRED macro (`IPG3344S`, `BAMLH0A0HYM2`, `VIXCLS`, `T10Y2Y`):** fetched as-of
  `rebalance_close_date` strictly for **descriptive regime breakdowns**. Never enters the score or gates.
- **Sample window:** First decision at the last XNYS session close of **January 2017** (after 252
  sessions of 2016 history); first fill at the first XNYS open of **February 2017**. End date is the
  last full calendar month-end in the frozen fetch manifest.

## 3. Eligibility Gate (Last XNYS Close of Month `m`)

Fail closed — count and report every exclusion by explicit reason (no silent drops):

1. `non_us_gaap_or_excluded_form`: not a `10-K`/`10-Q` US-GAAP filer.
2. `excluded_sic_or_ma`: SIC in `6000–6999`, payments processors `V, MA, PYPL` (`SIC 7389`), or pending
   cash M&A target (`SLAB, SYNA, VECO, BILL, NSC`).
3. `duplicate_issuer`: dual-class shares keep the higher 60-session median dollar volume (tie: ticker asc).
4. `raw_price_lt_5`: raw close `< $5.00`.
5. `dollar_vol_lt_5m`: 60-session median `(raw_close * raw_volume) < $5,000,000`.
6. `short_history`: fewer than `252` daily total-return bars ending on `m` (inclusive).
7. `stale_filing`: no valid filing or `rebalance_close_date - latest_filed_date > 180` calendar days.
8. `missing_feature`: any required raw factor for the arm is missing or non-finite (sub-reason logged,
   e.g. `missing_gpa`, `missing_mom`, `missing_sue`, `missing_inventory`).

## 4. Factors & Cross-Sectional Scoring (Zero Learned Parameters)

| Factor | Exact Definition (using latest filing with `filed_date < rebalance_close_date`) | Arm A | Arm B |
|---|---|---:|---:|
| `GP/A` | `TTM GrossProfit / Assets`. `GP_q = Revenues - CostOfRevenue` (fallback: `GrossProfit` if `CostOfRevenue` absent), summed over 4 most recent consecutive quarters; require `Assets > 0` (Novy-Marx 2013). | `1/3` | `1/4` |
| `MOM_12_1` | `(adj_close_{m-1} / adj_close_{m-12}) - 1` using month-end XNYS closes (skips month `m`). | `1/3` | `1/4` |
| `SUE` | `(EPS_q - EPS_{q-4}) / std(d_{q-1}..d_{q-k}, ddof=1)` where `EPS` is discrete diluted `EarningsPerShareDiluted` (`qtrs=1`, FSDS `uom='USD'`; Q4 derived as `FY(qtrs=4) - Q3_YTD` with `±$1M` rounding tolerance and `filed_date = 10-K filed_date` if discrete Q4 absent), **split-adjusted to the rebalance-date share basis** via cumulative split factors (prevents fake `-90%` drops on splits like `NVDA`/`AVGO`/`LRCX`/`KLAC`), `d_t = EPS_t - EPS_{t-4}`, and `k = min(8, available prior diffs)`. Exclude if `< 4` prior diffs or `std == 0`. | `1/3` | `1/4` |
| `SemiCycle` | `ΔGM_YoY - Δ(InventoryNet / Revenue)_YoY`, where `GM_q = GP_q / Revenue_q`. Require `Revenue_q > 0`, `Revenue_{q-4} > 0`, `InventoryNet_q > 0`, `InventoryNet_{q-4} > 0` (excludes pure-software / non-inventory names). | — | `1/4` |

- **Arm A (Primary — Broad US-GAAP, ~300–500 eligible names):** all eligible stocks passing §3.
- **Arm B (Counted 2nd trial — US Semi/Hardware/Infra Sub-Sleeve, ~40–60 eligible names):** Arm A
  eligible stocks restricted to SIC `3559`, `3570–3579`, `3661–3669`, `3670–3679`, `3825` (pure
  software SIC `7370–7379` and zero/missing-inventory names explicitly excluded). Fail month if `< 16`
  eligible names.
- **Normalization (primary):** within each arm's eligible pool at month `m`, **winsorize raw values at
  the 1st and 99th percentiles (`p1/p99`) before** computing sample mean and std (`ddof=1`), then
  standardize `z = (x - mean) / std` (halt if `std == 0`). Composite = equal-weight average of z-scores.
  Ties broken by ticker ascending.
- **Descriptive check (non-gate):** percentile-rank composite reported alongside primary z-score.

## 5. Portfolio, Execution & Costs

- **Rebalance clock:** signal at last XNYS close of month `m` → fill at first XNYS open of month
  `m+1` (open-to-open total return between rebalances; final partial period marked to manifest close).
- **Arm A primary:** `Top-15` equal weight (`1/15` each), long-only. Diagnostic table (non-gate):
  `Top-10` vs `Top-15` vs `Bottom-15` monotonicity.
- **Arm B primary:** `Top-8` equal weight (`1/8` each), long-only. Diagnostic: `Top-8` vs `Bottom-8`.
- **Cash:** any uninvested cash earns `SHY` total return (never `0%`).
- **Paper-bot mirror (not this research run):** `$5,000` notional, `Top-10` equal weight (`$500`
  each), Alpaca fractional shares with **`time_in_force="day"` ONLY (never `opg` — rejected by Alpaca
  for fractional orders)**, checking `asset.fractionable` at runtime (`docs/research/alpaca_paper_execution_2026.md`),
  separate `config/risk_factor.yaml` requiring **owner approval** (#286; unchanged `src/semiedge/safety/limits.py`
  and `config/risk.yaml`). **NO latched 5% DD halt in signal research**; owner-set **20% portfolio DD halt**
  applies strictly to the paper/live profile.
- **Turnover & Costs:** one-way turnover `= 0.5 * sum(|w_target - w_drifted|)` from price-drifted
  weights.
  - Decision: **`5 bps/side`**. Stress: **`10 bps/side`**. Diagnostic: **`2 bps/side`**.
  - Statutory fees in 2026: SEC §31 `$20.60/M` sells (`Apr 4–Dec 31, 2026`; `$0.00` earlier in 2026) +
    FINRA TAF `$0.000195/sh` sells (`$0.00` temporary pause `Oct 1–Dec 31, 2026`) + CAT `$0.000003/eq-sh`
    (buys & sells).

## 6. Comparators & Statistical Inference

- **Comparators (`adjustment=all`, identical rebalance dates):** Universe Equal-Weight (`UnivEW`,
  paired at same per-side bps for net-to-net comparisons; gross reported beside), `SPY`, `SMH`, `SHY`.
- **Jensen's alpha (OLS, Newey-West HAC SEs, Bartlett kernel, lag `3` months):**
  - Arm A: `(r_p - r_SHY) = α + β_SPY (r_SPY - r_SHY) + ε`
  - Arm B: `(r_p - r_SHY) = α + β_SPY (r_SPY - r_SHY) + β_SMH (r_SMH - r_SHY) + ε`
- **Bootstrap:** paired monthly circular block bootstrap on `Top-K - UnivEW` (`block = 6` months,
  `10,000` draws, seed `20261218`). Report mean spread, 95% CI, and `p(spread <= 0)`.

## 7. Pre-Registered Gates (Simultaneous, Evaluated Once per Arm)

- **Data-quality gate (MUST pass before computing ANY return or score-return statistic):**
  1. `>= 80%` valid 3-factor coverage across pre-feature-filter eligible stocks on `>= 90%` of rebalance dates.
  2. `0` future `filed_date` violations (`filed_date >= rebalance_close_date`).
  3. `5/5` manual 10-K/10-Q spot-check match on `NVDA, AMD, MU, TXN, JPM` (`JPM` confirms SIC exclusion).
- **Screening PASS (justifies Sharadar `$499/yr` confirmation; all required):**
  1. Annualized `Top-K - UnivEW > 0` after `5 bps/side` costs.
  2. Jensen's `α > 0` with Newey-West `t >= 1.5` (confirmatory bar on Sharadar `1998–2026`: `t >= 2.0`).
  3. `Top-K - UnivEW > 0` in `>= 60%` of calendar years (`2017` has 11 monthly returns, Feb–Dec).
  4. Annualized `Top-K - UnivEW > 0` under `10 bps/side` stress cost.
  5. Non-negative gross `Top-K - Bottom-K` diagnostic spread (`K=15` Arm A, `K=8` Arm B).
- **KILL:** Newey-West `t < 1.0` **OR** negative annualized `Top-K - UnivEW` after `5 bps/side`
  costs → archive as FAILED and save `$499/yr`.
- **INCONCLUSIVE:** any remaining outcome (`1.0 <= t < 1.5` with positive net spread, or failing only
  the calendar-year, stress, or monotonicity check) → no promotion, no tuning; owner decides.

## 8. Non-Goals & Change Log

- **Non-goals:** no sweeps over `K`, lookbacks, weights, z-score caps, staleness, or SIC lists; no
  stops/targets; no shorting or leverage; no macro timing in the score; no live trading; no edits to
  `config/risk.yaml` or `src/semiedge/safety/limits.py`; no Yahoo/Stooq/unofficial data.

| Date | Change | Reason |
|---|---|---|
| 2026-12-19 | Initial frozen spec (Arm A + Arm B), tightened with live SEC FSDS, corporate-action, split-adjusted EPS, pre-z-score winsorization, and Alpaca `day`-only fractional rules. | Pre-registered before any data fetch or return statistic (ground rule 3). |
| 2026-12-19 | Supersession banner wording only (F-1167): "before any return statistic"; MU price move labelled anecdotal. Spec body untouched. | Cross-provider review of #288. |
