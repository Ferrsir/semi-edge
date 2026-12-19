# Specification: `factor_etf_v1` (Primary `$5k` Multi-Factor ETF Baseline)

Status: **PROPOSED 2026-12-19 (pre-returns).** Primary automated deployment candidate for a `$5,000`
paper account (Alpaca Paper, **paper-only**). Frozen before any backtest return is computed
(ground rule 3). Any later change requires a dated change-log entry and results under both versions.

## 1. Why This Is the Primary `$5k` Baseline

Deep research on `factor_ranker_v1` showed that a monthly single-stock `Top-15` ranker at `$5,000`
suffers severe retail execution drag (`10–15 bps/side`), `STCG` tax drag (`−1.1%` to `−2.5%/yr` in
taxable accounts), single-name binary shocks (`SMCI`, BIS rules), and EDGAR maintenance cost.
Low-cost factor ETFs implement the same classic equity risk premia cleanly:

| Ticker | Role | Inception | ER | Why included |
|---|---|---|---:|---|
| `QUAL` | Quality sleeve | 2013-07-16 | 0.15% | Durable profitability/stability factor without single-stock goodwill/EDGAR bugs |
| `VLUE` | Value sleeve | 2013-04-16 | 0.15% | Negative-correlation offset to Quality/Momentum (protects against junk rallies) |
| `MTUM` | Momentum sleeve | 2013-04-16 | 0.15% | Size-independent momentum inside a low-turnover ETF tax wrapper |
| `SHY` | Defensive / cash | 2002-07-22 | 0.15% | Risk-free total-return parking asset when a sleeve is below trend |
| `SPY` | Primary benchmark | 1993-01-22 | 0.09% | Unhedged US large-cap passive comparator |
| `IEF` | 60/40 comparator | 2002-07-22 | 0.15% | Used strictly for the `60/40 SPY/IEF` benchmark (not traded) |

- **Zero survivorship bias, zero earnings blockers (`R16`), zero EDGAR dependency, `$0/mo` Alpaca data.**
- **Tax-wrapper advantage:** quarterly ETF rebalances cut short-term churn drastically vs monthly
  single-stock picking; still verify account type (Roth/IRA vs taxable) before any future live step.
- **No false alpha promise:** this is a disciplined, diversified **factor-tilt + crash-brake core**,
  designed to compound cleanly, run hands-free on paper, and serve as the **hurdle** that any
  single-stock R&D challenger (`factor_ranker_v2`) must beat after costs.

## 2. Data & Clock

- **Source:** Alpaca SIP daily bars, **`adjustment=all` (total return, splits + dividends)**,
  `2016-01-04` onward (SHA-256 manifest committed before running).
- **Fail closed:** missing XNYS sessions, non-finite/non-positive prices, or `placeholder_mask` hits
  halt the run with an explicit reason (never silently fill or substitute IEX).
- **Evaluation start:** first quarterly rebalance at the **last XNYS session close of December 2016**
  (after `>= 200` completed sessions of 2016 history); first fill at the **first XNYS open of
  January 2017** (note: ~40 quarterly rebalances through late 2026).

## 3. Two Pre-Registered Variants Only (`#trials += 2`, Zero Sweeps)

- **Variant S (`static_ew`):** fixed equal weight **`1/3 QUAL + 1/3 VLUE + 1/3 MTUM`**.
- **Variant T (`trend_brake_200d`):** for each sleeve `s` in `(QUAL, VLUE, MTUM)`:
  - Compute `SMA_200(s)` using the 200 completed daily `adjustment=all` closes ending at decision close `d`.
  - If `close_d > SMA_200(s)`: assign **`1/3`** to `s`.
  - Else (`close_d <= SMA_200(s)`): route that **`1/3`** to **`SHY`**.
  - (Zero-parameter check — no stop losses, no `5%` latched DD halt inside signal research, no
    threshold tuning, no inverse-vol regression scaling per Cederburg et al. 2020.)

## 4. Rebalance, Execution & Costs

- **Cadence:** Quarterly — decide at the last XNYS close of **Mar, Jun, Sep, Dec**; fill at the
  **first XNYS open** of **Apr, Jul, Oct, Jan**.
- **Paper-bot execution (Alpaca Paper, `#287`):** **`time_in_force="day"` ONLY** (never `opg` —
  rejected for fractional orders); verify `asset.tradable and asset.fractionable` at runtime;
  submit sells before buys; log arrival ref price vs fill price for real slippage calibration.
- **Costs:** decision **`2 bps/side`** (liquid multi-billion ETFs), stress **`5 bps/side`** +
  2026 statutory fees (SEC §31 `$20.60/M` sells Apr 4–Dec 31, 2026; FINRA TAF `$0.000195/sh` sells,
  `$0.00` pause Oct 1–Dec 31, 2026; CAT `$0.000003/eq-sh`).
- **Owner-approved risk profile required (`#286`):** separate `config/risk_factor.yaml` before live
  paper activation (`max_positions >= 4`, `max_gross_exposure_pct = 1.0`, `drawdown_halt_pct = 0.20`,
  all leverage/short/options/extended-hours flags `false`).

## 5. Comparators & Pre-Registered Gates

- **Comparators (`adjustment=all`, identical start/end):** `SPY` B&H, `60/40 SPY/IEF` quarterly
  rebalanced, `SHY` B&H.
- **Metrics:** CAGR, annualized vol, Sharpe vs `SHY`, max drawdown, Calmar, one-way turnover,
  calendar-year table, OLS alpha & beta vs `SPY` excess return (Newey-West HAC, lag 2 quarters).
- **Operational PASS (authorizes paper deployment — remember this is a core baseline, not a claim of
  statistically proven alpha):**
  1. Positive net CAGR above `SHY` at both `2 bps` and `5 bps/side`.
  2. Max drawdown **strictly shallower** than `100% SPY` (for Variant T) OR higher Sharpe vs `SHY`
     than `SPY` (for Variant S).
  3. **Variant selection rule (frozen):** adopt **Variant T** for the paper bot iff Variant T cuts
     max drawdown by `>= 25%` relative to Variant S **and** keeps `>= 85%` of Variant S's Sharpe vs
     `SHY`; otherwise adopt **Variant S** (simpler, lower turnover, zero whipsaw drag).
- **Paper-to-Live warning:** Live money is **prohibited** in code, config, and policy. Even after
  6–12 months of clean paper execution, any live-money decision requires explicit human owner review
  (`#31`), taxable-account verification, and realized slippage logging.

## 6. Non-Goals & Change Log

- **Non-goals:** no parameter sweeps over SMA window, weights, or ETF tickers; no `SMH` hindsight
  addition to v1; no options/leverage/shorts; no intraday trading; no edits to `config/risk.yaml` or
  `src/semiedge/safety/limits.py`.

| Date | Change | Reason |
|---|---|---|
| 2026-12-19 | Initial frozen spec (Variant S + Variant T). | Primary `$5k` automated baseline following 2026-12-18 deep audit. |
