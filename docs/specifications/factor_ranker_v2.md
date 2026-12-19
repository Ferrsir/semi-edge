# Specification: `factor_ranker_v2` (Single-Arm Sector-Neutral Equity R&D Challenger)

Status: **PROPOSED 2026-12-19 (pre-returns).** Replaces superseded [`factor_ranker_v1.md`](factor_ranker_v1.md)
*before* any return statistic (ground rule 3; SEC EDGAR fundamentals were inspected only to verify tag mapping, no returns). **R&D challenger only** — must beat the
low-cost ETF baseline [`factor_etf_v1.md`](factor_etf_v1.md) net of costs to justify single-stock
complexity. Paper-only; no live trading.

## 1. What Changed vs. Superseded `v1` (All Before Returns!)

| Change | Why (peer-reviewed / live 2026 evidence) |
|---|---|
| Dropped `SUE` / PEAD | Dead in large/mid-cap monthly `10-Q/10-K` entry (`Subrahmanyam 2026`, `Martineau 2021`, `Livnat & Mendenhall 2006`, 16–30 day latency). |
| Dropped `SemiCycle` & `Arm B` | Unscaled stock/flow bug, inverted at cycle turns (`MU` 2026), `~1.4–2.4` effective bets, goodwill distortion, SIC mismatch. |
| Upgraded `GP/A` → `CbOP` (fallback `OP/A`) | Cash-based operating profitability (`Ball et al. 2016`: `t = 6.29`) removes SG&A noise, R&D distortion, and accruals. |
| Added **Value (`EBIT / EV`)** | Missing negative-correlation offset (`~−0.44` vs Quality) to survive junk-rally whipsaws (`2009`, `Nov 2020`, `Jan 2023`). |
| `MOM_12_1` → **`MOM_12_7`** | Intermediate momentum drives the premium without `6–2` reversal noise (`Novy-Marx 2012`). |
| Sector-neutralized + **`Top-30` / hold-to-`60`** buffer | Removes tech/pharma/goodwill sector skew, cuts idio TE (`25%/√30 = 4.6%` vs `6.5%`), halves turnover. |
| **Quarterly** rebalance (not monthly) | Cuts retail execution drag and short-term churn (`#trials`: **1 arm only**, not 2!). |

## 2. Disclosures & Tax Warning

- **Survivorship bias (`Alpaca Free 2016–2026`):** Missing delistings add roughly **`+1% to +2%/yr`**
  level bias (`Elton, Gruber & Blake 1996`; `Shumway 1997`). Treat Alpaca results as a **falsification
  screen only** — confirmatory promotion requires **Sharadar `1998–2026`** (`$499/yr`, delisted included; any purchase requires explicit owner approval).
- **Multiple testing:** Counted as **1 trial** (`#trials += 1`). With `~20` prior repo trials, a 10-year
  backtest **cannot prove** `IR = 0.3–0.4`; it can only **falsify** bad designs.
- **Tax account note:** Even buffered quarterly stock picking realizes higher capital-gains drag than
  ETFs in US taxable accounts. **Roth/IRA is strongly preferred** if ever traded live.
- **Filing scope:** US-GAAP `10-K`/`10-Q` only (`form IN ('10-K','10-Q','10-K/A','10-Q/A')`,
  `version.startswith('us-gaap/')`). Excludes foreign `20-F`/`6-K` ADRs (`TSM, ASML, STM, ARM, UMC,
  ASX, GFS`), Financials/REITs (`SIC 6000–6999` incl. `MSTR` at `6199`), payments (`V, MA, PYPL` at
  `SIC 7389`), and pending cash M&A targets (`SLAB, SYNA, VECO, BILL, NSC`).

## 3. Data & Eligibility Gate (Last XNYS Close of Mar, Jun, Sep, Dec)

- **Alpaca SIP:** `adjustment=all` (total return, `MOM_12_7`, benchmarks) + `adjustment=raw`
  (eligibility only: raw close `>= $5.00`, 60-session median `$VOL >= $5M`, `>= 252` daily bars).
- **SEC EDGAR FSDS (`YYYYqN.zip`, `2014q1+`):** exact rules in
  [`sec_edgar_tag_mapping.md`](../research/sec_edgar_tag_mapping.md) (`segments == ''`, `coreg == ''`,
  `uom IN ('USD','shares')`, banned decoy tags, per-`(cik, ddate, qtrs)` resolution, dedup
  `ORDER BY filed ASC, accepted ASC, adsh ASC` keeping **first** `filed_date < rebalance_close_date`,
  max staleness `<= 180` cal days, CIK reorg bridge e.g. `SYY`).
- **Dual-class dedup:** keep higher 60d median `$VOL` per issuer (tie: ticker asc).
- **Fail closed:** log explicit counts for every exclusion reason (`non_us_gaap_or_excluded_form`,
  `excluded_sic_or_ma`, `duplicate_issuer`, `raw_price_lt_5`, `dollar_vol_lt_5m`, `short_history`,
  `stale_filing`, `non_positive_ev_or_assets`, `missing_quality`, `missing_value`, `missing_momentum`).

## 4. Three Equal-Weight Pillars (Zero Learned Parameters, Sector-Neutral)

1. **Quality (`CbOP`):** TTM Cash-Based Operating Profitability scaled by `Assets`
   (`Ball et al. 2016`), adding back R&D (`ResearchAndDevelopmentExpense` when reported):
   `(GrossProfit − SG&A + R&D − ΔWorkingCapitalAccruals) / Assets`.
   If operating-cash/working-capital lines are unavailable on a filing, fall back deterministically
   to **R&D-adjusted `OP/A`** (flag `quality_fallback_opa` count; fail row if `Assets <= 0` or both missing).
2. **Value (`EBIT / EV`):** TTM Operating Income (`EBIT`) divided by Enterprise Value
   (`MarketCap_raw + TotalDebt − CashAndEquivalents`, where `MarketCap_raw = raw_close * diluted_or_basic_shares_PIT`,
   split-safe). Exclude rows with `EV <= 0`.
3. **Momentum (`MOM_12_7`):** `(adj_close_{m-7} / adj_close_{m-12}) - 1` using month-end XNYS
   total-return closes (`Novy-Marx 2012`; skips the most recent 6 months!).

- **Sector neutralization:** group eligible stocks by **2-digit SIC major group** (or mapped 9-sector
  table; groups with `< 10` stocks pool into `"other"`). Within each group at rebalance date `m`:
  1. **Winsorize raw factor values *before* computing mean/std** using robust `median ± 3.0 × (1.4826 × MAD)`
     (immune to single-stock outliers even in 10–60 stock sector groups, where linear `p1/p99` leaks
     extreme values; fallback to `p5/p95` only if `MAD == 0`).
  2. Standardize `z = (x − mean) / std` (`ddof=1`; halt factor within group if `std == 0`).
- **Composite score:** **`(1/3) * z(CbOP) + (1/3) * z(EBIT/EV) + (1/3) * z(MOM_12_7)`** (ties: ticker asc).

## 5. Buffered Portfolio, Execution & Costs

- **Cadence:** Quarterly (decide last XNYS close of Mar/Jun/Sep/Dec; fill first XNYS open next month).
- **Hysteresis buffer (slashes turnover):**
  - Target size: **`K = 30`** equal weight (`1/30` each; at `$5k` fractional = `~$167`/position).
  - **Hold rule:** keep every currently held eligible stock ranked **`<= 60`**.
  - **Buy rule:** fill remaining open slots (`30 − n_kept`) with the highest-ranked *unheld* stocks.
  - (If `< 30` eligible stocks exist, halt rebalance with explicit error.)
- **Costs:** decision **`10 bps/side`** (realistic blended retail mid/large-cap open!), stress
  **`15 bps/side`**, diagnostic **`5 bps/side`** + 2026 SEC §31 / FINRA TAF (`Oct 1–Dec 31` pause) / CAT.
- **Uninvested cash:** earns `SHY` total return. **NO latched `5%` DD halt in signal research.**

## 6. Comparators & Pre-Registered Gates (Evaluated Once)

- **Comparators:** **`factor_etf_v1` (Variant S & T)**, `UnivEW`, `SPY`, `SHY`.
- **Data-quality gate (before ANY return):** `>= 75%` valid 3-pillar coverage on `>= 90%` of
  rebalance dates; `0` future `filed_date` violations; `5/5` manual 10-K/10-Q checks (`NVDA, AMD, MU,
  TXN, JPM`; the `JPM` check verifies that the SIC 6000–6999 exclusion path correctly drops it, the
  other four verify extracted values).
- **Conventions (pinned before any run):** returns are quarterly rebalance-to-rebalance (fill-open to
  next fill-open), net of costs including the initial deployment's cost, with `SPY`/`SHY` over identical
  windows and excess returns over `SHY`. One-way turnover counts the initial `100%` deployment as `1.0`;
  annualized = sum over rebalances ÷ years. HAC is Bartlett Newey-West, lag 2, **no small-sample
  correction**. Statutory fees as in [`factor_etf_v1.md`](factor_etf_v1.md) §5.
- **Screening PASS (the only outcome that makes a Sharadar `$499/yr` confirmation purchase eligible
  for an owner decision; ALL required):**
  1. Net total return CAGR beats **`factor_etf_v1` Variant S** at `10 bps/side` (otherwise just buy the ETFs!).
  2. Net `Top-30 − UnivEW > 0` at `10 bps/side` and `>= 0` at `15 bps/side`.
  3. OLS Jensen's `α > 0` vs `(SPY − SHY)` with Newey-West (lag 2 quarters) `t >= 1.5`
     *(note: confirmatory bar on Sharadar `1998–2026` is `t >= 2.0`, labeled honestly against `M ~ 20` repo trials)*.
  4. Annualized one-way turnover `<= 120%/yr` (proves the buffer works).
  5. Positive net `Top-30 − Bottom-30` diagnostic spread.
- **Outcome rule (exhaustive):** **Screening PASS** = all of gates 1–5. **Anything other than Screening
  PASS — including `1.0 <= t < 1.5`, `Top-30 − UnivEW > 0` at `10 bps` but `< 0` at `15 bps`, turnover
  `> 120%/yr`, or a non-positive `Top-30 − Bottom-30` spread — means: no Sharadar purchase; archive as
  FAILED/INCONCLUSIVE; stay on `factor_etf_v1`.** No tuning or re-run. (The `KILL` cases — fails to beat
  `factor_etf_v1`, or `t < 1.0`, or `Top-30 − UnivEW <= 0` — are a subset of this rule.) Even a
  Screening PASS only makes the purchase *eligible*; spending needs explicit owner approval.

## 7. Non-Goals & Change Log

- **Non-goals:** no parameter sweeps over `K`, buffer (`60`), lookbacks, weights, or sectors; no ML/GBDT;
  no `SUE`, `SemiCycle`, or semi-only `Arm B`; no live trading; no edits to `risk.yaml`/`limits.py`.

| Date | Change | Reason |
|---|---|---|
| 2026-12-19 | Initial frozen spec (replaces `factor_ranker_v1.md` pre-returns). | Incorporates Tracks A/B/C deep research: `CbOP`, `EBIT/EV`, `MOM_12_7`, sector neutrality, `30/60` buffer, quarterly cadence, ETF hurdle. |
| 2026-12-19 | Robust MAD winsorization before z-scoring (before any returns). | Linear `p1/p99` leaks outliers in small sector groups. |
| 2026-12-19 | Make the outcome space exhaustive (F-1163); pin return/turnover/HAC/fee conventions (F-1164); clarify JPM check and owner approval for spend (F-1168); exclusion keys `missing_quality/value/momentum` to match the code skeleton (F-1161); "before any return statistic" wording (F-1167). | Cross-provider review of #288. Still pre-returns; no factor, threshold, K, buffer or cadence changed. |
