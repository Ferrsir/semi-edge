# Track 2: Universe, Corporate-Action & Ticker/CIK Audit (as of 2026-12-19)

**Audit scope (read-only on repo; live verification via SEC EDGAR + web search on 2026-12-19):**
- Existing repo universes inspected: `U16` (16), `U80` (80), `X60` (60), `U60H` (60), `Y60` (60) — all pairwise **disjoint** (0 overlaps; `U16 ⊂ U80`).
- Requested US semi/supply-chain additions (`SEMI_ADD`, 37 tickers) + targeted checks (`ANSS`, `P`, `SNDK`, `PLAB`, `KEYS`, `TSEM`, `IMOS`, `HIMX`, legacy `SYY` CIK `0000096021`).
- Authoritative SEC EDGAR sources queried directly: `sec.gov/files/company_tickers_exchange.json` (10,331 rows), `data.sec.gov/submissions/CIK{cik}.json` (300 core tickers + 5 bonus checks + `SYY` legacy CIK), and `data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json` (all 14 non-US-incorporated `10-K/10-Q` filers, 10 `20-F` semi filers, and 11 recently reorganized/split/Ch.11/bonus names).

**Companion CSV outputs (same directory):**
- `semi_us_gaap_sleeve.csv` — 84 verified `10-K/10-Q` US-GAAP semi / optical / AI-infra names (75 `yes`, 6 `conditional`, 3 `no` pending M&A).
- `excluded_foreign_and_stale.csv` — 60 rows covering delisted/acquired, renamed, pending M&A targets, CIK reorg / fresh-start Ch.11 warnings, `20-F/6-K` foreign private issuers (13 semi + 7 non-semi), Financials/REITs/payment networks.

---

## 1. Executive Summary & Clean Counts

| Set | Raw Count | Excluded / Replaced | Clean US-GAAP `10-K/10-Q` Count | Removed / Actioned Tickers |
| --- | ---: | ---: | ---: | --- |
| `U16` (`config/universe.yaml`) | 16 | 2 | **14** | `ASML`, `TSM` (`20-F`) |
| `U80` (`config/u80/universe.yaml`) | 80 | 9 removed, +1 (`P` for `PSTG`) | **72** | `QRVO` (delisted), `PSTG`→`P`, `ARM`, `ASML`, `GFS`, `NVMI`, `STM`, `TSM`, `UMC` (`20-F`) |
| `X60` (`config/x60/universe.yaml`) | 60 | 15 | **45** | Banks/brokers/card/insurer/REITs/payment nets: `AMT`, `AXP`, `BAC`, `BLK`, `C`, `GS`, `JPM`, `MA`, `MS`, `PLD`, `SCHW`, `SPG`, `UNH`, `V`, `WFC` |
| `U60H` (`config/h6/universe.yaml`) | 60 | 7 | **53** | `CI`, `HUM`, `TRV` (insurers), `O`, `PSA` (REITs), `NSC` (pending `UNP` merger), `SYY` (2026-12-16 CIK reorg; bridgeable) |
| `Y60` (`config/y60/universe.yaml`) | 60 | 18 | **42** | `CFLT`, `EA`, `ROKU` (delisted), `BILL` (pending buyout), `BABA`, `BIDU`, `JD`, `NIO`, `PDD`, `SE`, `SPOT` (`20-F`), `AFRM`, `COIN`, `HOOD`, `MSTR`, `PYPL`, `SOFI`, `UPST` (financials/payments) |
| `SEMI_ADD` (37 prompt names) | 37 | 6 | **31** | `ASX`, `CAMT`, `SIMO` (`20-F`), `SLAB`, `SYNA`, `VECO` (pending M&A); `WOLF` kept with fresh-start flag |
| **`U80 ∪ X60 ∪ U60H`** | **200** | **31 removed, +1 (`P`)** | **170** | Core non-Y60 union |
| **`U80 ∪ X60 ∪ U60H ∪ Y60`** | **260** | **49 removed, +1 (`P`)** | **212** | Full existing repo union |
| **`+ SEMI_ADD`** | **297** | **55 removed, +1 (`P`)** | **243** | Still ~107–257 short of 350–500 target |
| **`+ SNDK, PLAB, KEYS` (bonus verified)** | **300** | **55 removed, +1 (`P`)** | **246** | Clean baseline before S&P 500 backfill |

> **Key takeaway on target size:** Even pooling *every* existing repo list (`U80 + X60 + U60H + Y60`) plus all 37 `SEMI_ADD` tickers and `SNDK/PLAB/KEYS` only yields **246** clean US-GAAP `10-K/10-Q` non-financial/non-REIT names. Reaching **350–500** requires adding ~150–205 non-overlapping S&P 500 operating companies (Section 5).

---

## 2. Corporate Actions, Delistings, Splits, Spin-Offs & Pending M&A (through 2026-12-19)

### 2.1 Delisted / Acquired / Ticker-Changed (HARD FIXES)

| Ticker | Set(s) | CIK | Event & Date | SEC Evidence | Action |
| --- | --- | --- | --- | --- | --- |
| **`QRVO`** | `U80` | `0001604778` | Acquired by **`SWKS`** 2026-10-05 ($32.50 cash + 0.960 `SWKS`/sh). Delisted Nasdaq 2026-10-06. | `25-NSE` 2026-10-05; `15-12G` 2026-10-15; missing from `company_tickers_exchange.json`. | **Remove** (keep as historical PIT row prior to 2026-10-05 only). |
| **`ANSS`** | (checked) | `0001013462` | Acquired by **`SNPS`** 2025-07-17 ($35B; $199.91 cash + 0.3399 `SNPS`/sh). Delisted Nasdaq 2025-07-18. | `25-NSE` 2025-07-17; `15-12G` 2025-07-29; last `10-Q` 2025-04-30. | **Exclude** (already absorbed into `SNPS`). |
| **`CFLT`** | `Y60` | `0001699838` | Acquired by **`IBM`** 2026-03-17 ($11B EV; $31/sh cash). | `25-NSE` 2026-03-17; `15-12G` 2026-03-27; last `10-K` 2026-02-11. | **Remove**. |
| **`EA`** | `Y60` | `0000712515` | Take-private closed 2026-08-04 ($55B PIF / Silver Lake / Affinity consortium). | `25-NSE` 2026-08-04; `15-12G` 2026-08-14. | **Remove**. |
| **`ROKU`** | `Y60` | `0001428439` | Acquired by **Fox Corp** 2026-11-06 ($22B; $95.30 cash + 0.9799 `FOXA`/sh). Halted 2026-11-09. | `25-NSE` 2026-11-06; `15-12G` 2026-11-16. | **Remove**. |
| **`PSTG` → `P`** | `U80` | `0001474432` | Rebranded Pure Storage → **Everpure, Inc.** (Feb 2026); NYSE ticker changed **`PSTG` → `P`** effective **2026-04-17**. Added to S&P 500 2026-09-21. | Same CIK `0001474432`; `tickers=['P']`; `10-Q` 2026-12-09. | **Rename** `PSTG` → `P` (preserve history via CIK `0001474432`). |

### 2.2 Pending M&A Targets (EXCLUDE from GP/A & Momentum — trade as merger-arb spreads)

| Ticker | Set(s) | CIK | Acquirer & Terms | SEC Evidence | Expected Close |
| --- | --- | --- | --- | --- | --- |
| **`SLAB`** | `SEMI_ADD` | `0001038074` | **`TXN`** — $7.5B EV, $231/sh all-cash (announced 2026-02-04; shareholder approved 2026-04-30). | `DEFM14A` 2026-03-27; `PREM14A` 2026. | H1 2027 |
| **`SYNA`** | `SEMI_ADD` | `0000817720` | **`ON`** — $5.7B all-cash (amended Oct 2026; shareholder approved Nov 2026). | `DEFM14A` 2026-10-19; `PREM14A` 2026. | Mid-2027 |
| **`VECO`** | `SEMI_ADD` | `0000103145` | **`ACLS`** — definitive merger agreement announced 2025-09-30. | `DEFM14A` 2025-12-31. | Late Q1 2027 |
| **`BILL`** | `Y60` | `0001786352` | **TPG / Corpay** — ~$6B, $63.25/sh all-cash take-private (announced 2026-11-19). | `PREM14A` **2026-12-18** (1 day ago). | H1 2027 |
| **`NSC`** | `U60H` | `0000702165` | **`UNP`** — $85B ($88.82 cash + 1 `UNP`/sh, announced Jul 2025; STB Docket FD 36873). | `DEFM14A` 2025-10-01. | 2027 (STB review) |

### 2.3 CIK Reorganization, Bankruptcy Fresh-Start, Splits & Major Balance-Sheet Discontinuities (CRITICAL FOR `GP/A`!)

| Ticker | Set(s) | CIK | Event & Date | Quant / Data Pipeline Impact |
| --- | --- | --- | --- | --- |
| **`SYY`** | `U60H` | `0002134688` (new) / `0000096021` (legacy) | **3 days ago (2026-12-16):** Sysco acquired Jetro Restaurant Depot ($21.6B cash + 91.5M sh) and formed successor parent **Sysco Holdings Corp** (same ticker `SYY`, new CUSIP `87184T 101`). | `company_tickers_exchange.json` **already points `SYY` to `0002134688`**, which has **0 historical `10-K/10-Q` filings**. Must bridge to `0000096021` (`10-K` 2026-08-21, `10-Q` 2026-11-04) and flag asset step-up. |
| **`WOLF`** | `SEMI_ADD` | `0000895419` | Prepackaged **Chapter 11** filed 2025-06-30; emerged **2025-09-29** (cut ~$4.6B debt, old equity cancelled via `25-NSE` 2025-09-29; case closed Sep 2026). Still trades NYSE `WOLF` (`10-K` 2026-08-20, `10-Q` 2026-11-05, `us-gaap` USD). | **Fresh-start accounting break on 2025-09-29.** Pre-emergence equity & balance-sheet ratios are NOT comparable to successor equity. Flag `conditional` / reset history at 2025-09-29. |
| **`KLAC`** | `U16`/`U80` | `0000319201` | **10-for-1 forward stock split** (record 2026-06-04, effective after close **2026-06-11**, split-adjusted **2026-06-12**). | Verify bar provider split adjustment across 2026-06-12 before running momentum/ATR/backtests. |
| **`INTC`** | `U16`/`U80` | `0000050863` | **Altera 51% sale** to Silver Lake ($4.46B, closed Sep 2025, deconsolidated); **US govt 9.9% equity stake** ($8.9B CHIPS restructuring, Aug 2025; diluted Aug 2026 after $20B offering at $95/sh). | Major revenue/asset/share-count discontinuities in 2025–2026; flag YoY `GP/A` & dilution jumps. Active `10-K/10-Q` (`2026-10-30`). |
| **`SMCI`** | `U16`/`U80` | `0001375365` | Delayed filings resolved **2025-02-25** (BDO new auditor; Nasdaq Rule 5250(c)(1) compliance regained). FY25 `10-K` (Aug 2025), FY26 `10-K` (**2026-08-31**), `10-Q` (**2026-11-06**) all current. | Keep in universe, but retain governance/ICFR risk flag (historical adverse ICFR opinion). |
| **`WDC` / `SNDK`** | `U80` / new | `0000106040` / `0002023554` | **`WDC` spun off SanDisk (`SNDK`) 2025-02-24** (tax-free NAND separation). `WDC` is now pure-play HDD; `SNDK` trades Nasdaq (`10-K` 2026-08-17, `10-Q` 2026-10-30). | Add `SNDK` (short standalone history). Expect YoY `GP/A` discontinuity on `WDC`. |
| **`HON`** | `X60` | `0000773840` | 3-way split: spun off **`SOLS`** (Solstice Advanced Materials, Oct 2025, verified `10-K/10-Q` CIK `0002064953`) & **`HONA`** (Honeywell Aerospace, **2026-06-29**, 1-for-2) + **1-for-2 reverse split** on `HON` (rebranded Honeywell Technologies). | Severe price-split & balance-sheet continuity break in Jun 2026; verify reverse-split adjustment. |
| **`CMCSA`** | `X60` | `0001166691` | Spun off **`VSNT`** (Versant Media Group, **2026-01-02**, 1-for-25). | Minor asset/revenue step-down in Q1 2026. |
| **`FDX`** | `X60` | `0001048911` | Spun off **`FDXF`** (FedEx Freight, **2026-06-01**, 1-for-2; retained 19.9%). | Revenue/asset step-down in mid-2026. |
| **`BDX`** | `U60H` | `0000010795` | Reverse Morris Trust spin-merge of Biosciences & Diagnostics into **Waters (`WAT`)**, closed **2026-02-09** ($4B cash to `BDX`). | Asset/revenue step-down in 2026. |
| **`KMB`** | `U60H` | `0000055785` | Completed **$48.7B acquisition of Kenvue (`KVUE`)** on **2026-11-02** ($3.50 + 0.14625 `KMB`/sh). | Massive goodwill/asset-base jump for `GP/A` in Q4 2026. |
| **`SWKS`** | `U80` | `0000004127` | Absorbed `QRVO` **2026-10-05** (cash + stock). | Step-change in Total Assets / Inventory / Goodwill starting Q1 FY27. |
| **`SNPS`** | `U16`/`U80` | `0000883241` | Absorbed `ANSS` ($35B) **2025-07-17**. | Goodwill/assets step-up depresses raw `GP/A` post-close (classic M&A distortion). |
| **`MRVL`** | `U16`/`U80` | `0001835632` | Closed **Celestial AI** ($3.25B upfront) & **XConn** ($540M) Feb 2026; added S&P 500 Jun 2026. | Goodwill/intangible increase in FY27. |
| **`SITM` / `DIOD`** | `SEMI_ADD` | `0001451809` / `0000029002` | `SITM` closed $1.5B Renesas Timing acq **2026-07-01**; `DIOD` closed ElevATE Semi Aug 2026. | Note for `SITM` YoY `GP/A` step-change. |

> **Pipeline false-positive trap discovered (`25-NSE`):** Large-cap US issuers (`AAPL`, `AMGN`, `AMT`, `BDX`, `BKNG`, `C`, `CL`, `CMCSA`, `DOV`, `ECL`, `EMR`, `FDX`, `GE`, `GIS`, `GLW`, `HON`, `IBM`, `KO`, `LLY`, `MCK`, `MDT`, `MMM`, `MO`, `MRK`, `MS`, `NEE`, `ORCL`, `PEP`, `PG`, `PLD`, `PM`, `T`, `TMO`, `UPS`, `V`, `VZ`, `WMT`, `ZBH`) filed `25-NSE` in 2025–2026 — those are **matured bond/note series delistings**, NOT equity delistings. Never filter equities by `25-NSE` alone; require `15-12G`/`15-12B` OR absence from `company_tickers_exchange.json` (plus active equity check)!

---

## 3. Filing Regime Classification (`10-K/10-Q` US-GAAP vs `20-F/6-K` Foreign)

> **Rule:** Classify strictly by **SEC filing form (`10-K`/`10-Q`) + XBRL taxonomy (`us-gaap` in `USD`)**, **NOT** by headquarters or country of incorporation.

### 3.1 Verified Foreign Private Issuers (`20-F/6-K`) — **Excluded from v1 `10-Q/10-K` Pipeline**

#### Semi / Semi-Cap (13 tickers — price-only / v2 `20-F` adapter candidate list)

| Ticker | Set | CIK | Domicile | XBRL Taxonomy (`companyfacts`) | Assets Units | `6-K` XBRL? | Latest `20-F` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`TSM`** | `U16`/`U80` | `0001046179` | Taiwan | `ifrs-full` (334), `us-gaap` = **0** | TWD | No | 2026-04-16 |
| **`UMC`** | `U80` | `0001033767` | Taiwan | `ifrs-full` (352), `us-gaap` = **0** | TWD | No | 2026-04-30 |
| **`ASX`** | `SEMI_ADD` | `0001122411` | Taiwan | `ifrs-full` (358), `us-gaap` = **0** | TWD | No | 2026-04-01 |
| **`GFS`** | `U80` | `0001709048` | Cayman Islands (NY HQ) | `ifrs-full` (260), `us-gaap` = **0** | USD | No | 2026-02-27 |
| **`ASML`** | `U16`/`U80` | `0000937966` | Netherlands | `us-gaap` (623), `ifrs` = 0 | **EUR** | No (`20-F` only) | 2026-02-25 |
| **`STM`** | `U80` | `0000932787` | Netherlands | `us-gaap` (700), `ifrs` = 0 | USD | No (`20-F` only) | 2026-02-26 |
| **`SIMO`** | `SEMI_ADD` | `0001329394` | Cayman Islands | `us-gaap` (359), `ifrs` = 0 | **TWD / USD** | No (`20-F` only) | 2026-04-30 |
| **`ARM`** | `U80` | `0001973239` | UK | `us-gaap` (290), `ifrs` = 0 | USD | **Yes** (unstandardized `6-K`) | 2026-05-26 |
| **`NVMI`** | `U80` | `0001109345` | Israel | `us-gaap` (330), `ifrs` = 0 | USD | **Yes** (unstandardized `6-K`) | 2026-02-17 |
| **`CAMT`** | `SEMI_ADD` | `0001109138` | Israel | `us-gaap` (477), `ifrs` = 0 | USD | **Yes** (unstandardized `6-K`) | 2026-03-19 |
| **`TSEM`** | (bonus) | `0000928876` | Israel | `20-F/6-K` (not `10-Q`) | — | — | 2026-04-30 |
| **`IMOS`** | (bonus) | `0001123134` | Taiwan | `20-F/6-K` (not `10-Q`) | — | — | 2026-04-14 |
| **`HIMX`** | (bonus) | `0001342338` | Cayman Islands | `20-F/6-K` (not `10-Q`) | — | — | 2026-03-27 |

> **Critical catch:** **`GFS` (GlobalFoundries)** looks American (Malta, NY HQ) and sits in `U80`, yet is Cayman-incorporated and files **`20-F`/`6-K` under IFRS (`us-gaap=0`)**. **`ARM`**, **`NVMI`**, and **`CAMT`** are the easiest v2 unlocks (USD `us-gaap` with quarterly `6-K` XBRL), followed by **`STM`**, **`SIMO`**, **`ASML`** (annual `20-F` only; `ASML` in EUR). Note `TSM`, `ASML`, `ARM`, `GFS`, `STM`, `UMC`, `ASX`, `NVMI`, `CAMT`, `SIMO` remain tradable **price-only** symbols (e.g., for momentum sleeves or `SMH` tracking) — only exclude them from the v1 `10-Q` fundamental ranker.

#### Non-Semi `20-F/6-K` Issuers (7 tickers — all in `Y60`)
`SE` (`0001703399`, Cayman/SG), `BABA` (`0001577552`, Cayman/CN), `JD` (`0001549802`, Cayman/CN), `PDD` (`0001737806`, Cayman/IE/CN), `BIDU` (`0001329099`, Cayman/CN), `NIO` (`0001736541`, Cayman/CN), `SPOT` (`0001639920`, Luxembourg).

### 3.2 Foreign-Incorporated BUT Active `10-K/10-Q` US-GAAP Domestic Filers (**KEEP in v1!**)

Verified live in `companyfacts` (and `10-K/10-Q` submissions for `STX`): **all 18** file `10-K/10-Q` with Q3/Q4 2026 `Assets` in `us-gaap` `USD`:

| Ticker | Set | CIK | Domicile / HQ | `us-gaap` / `ifrs-full` Tags | Pipeline Gotcha |
| --- | --- | --- | --- | --- | --- |
| **`NXPI`** | `U80` | `0001413447` | Netherlands NV | 616 / 0 | Clean (`10-K/10-Q` since 2019; last `20-F` 2019-03-01) |
| **`CRDO`** | `U80` | `0001807794` | Cayman (Grand Cayman) | 270 / 0 | Clean |
| **`FN`** | `U80` | `0001408710` | Cayman (Grand Cayman) | 536 / 0 | Clean |
| **`CLS`** | `U80` | `0001030894` | Canada (Toronto) | **242 / 212** | **Hybrid taxonomy!** Last `20-F` 2024-03-11; filter `us-gaap` only (~2–3y history) |
| **`SHOP`** | `U80` | `0001594805` | Canada (Ottawa) | 356 / 0 | Clean (`10-K/10-Q`; last `20-F` 2016-02-17) |
| **`TEAM`** | `U80` | `0001650372` | US-redomiciled (SF HQ) | **310 / 225** | **Hybrid taxonomy!** Legacy `ifrs-full`; filter `us-gaap` only; no `InventoryNet` |
| **`FLEX`** | `SEMI_ADD` | `0000866374` | Singapore (Austin TX HQ) | 615 / 0 | Clean |
| **`ICHR`** | `SEMI_ADD` | `0001652535` | Cayman (Fremont CA HQ) | 319 / 0 | Clean |
| **`NVT`** | `SEMI_ADD` | `0001720635` | Ireland plc (London HQ) | 353 / 0 | Clean |
| **`TEL`** | `SEMI_ADD` | `0001385157` | Ireland plc (Galway HQ) | 484 / 0 | Clean |
| **`AOSL`** | `SEMI_ADD` | `0001387467` | Bermuda (Sunnyvale CA HQ) | 446 / 0 | Clean (`USD`) |
| **`AMBA`** | `SEMI_ADD` | `0001280263` | Cayman (Santa Clara CA HQ) | 375 / 0 | Clean (`USD`) |
| **`STX`** | `U80` | `0001137789` | Ireland plc (Singapore HQ) | `us-gaap` | Clean |
| **`ETN`** | `U60H` | `0001551182` | Ireland plc (Dublin HQ) | 474 / 0 | Clean (`USD`) |
| **`LIN`** | `X60` | `0001707925` | Ireland plc (UK HQ) | 469 / 0 | **No `GrossProfit` tag** — derive `Rev - COGS` |
| **`MDT`** | `U60H` | `0001613103` | Ireland plc (Galway HQ) | 536 / 0 | Clean |
| **`SLB`** | `X60` | `0000087347` | Curaçao (Houston TX HQ) | 551 / 0 | **No `GrossProfit` tag** — derive `Rev - COGS` |
| **`MELI`** | `Y60` | `0001099590` | DE-inc (Montevideo HQ) | 615 / 0 | Clean (`us-gaap` `USD`) |

*(18 listed above including DE-inc `MELI`.) Note also for **ALL** `us-gaap` filers: do NOT assume `us-gaap:GrossProfit` exists (e.g., `LIN`, `SLB`) — implement an explicit fallback hierarchy `GrossProfit` → `Revenue - CostOfRevenue/CostOfGoodsAndServicesSold` with fail-closed logging when neither exists.*

---

## 4. Financials / REITs / Non-Operating Exclusion Rules (for `GP/A` Core Ranker)

In Novy-Marx gross-profitability (`GP/A = (Rev - COGS) / Total Assets`) and inventory-cycle factors, **exclude** firms whose balance sheet consists of financial assets/deposits/policy reserves/real estate instead of operating assets:

1. **Hard SIC Exclude — `6000 <= SIC <= 6999` (24 tickers found across audited sets):**
   - Banks (`6021`): `BAC`, `C`, `JPM`, `WFC` (`X60`).
   - Credit / Finance Services / Crypto Treasury (`6141`, `6199`): `AXP` (`X60`); `AFRM`, `COIN`, `MSTR`, `SOFI`, `UPST` (`Y60`). *(Note `MSTR` / Strategy Inc is classified `SIC 6199` — BTC treasury vehicle!)*
   - Broker-Dealers / Asset Managers (`6211`): `BLK`, `GS`, `MS`, `SCHW` (`X60`); `HOOD` (`Y60`).
   - P&C Insurers (`6331`): `TRV` (`U60H`).
   - Managed Care / Health-Plan Insurers (`6324`): `UNH` (`X60`); `CI`, `HUM` (`U60H`) — policy reserves/MLR distort `GP/A` and inventories.
   - Equity REITs (`6798`): `AMT`, `PLD`, `SPG` (`X60`); `O`, `PSA` (`U60H`) — evaluate via FFO/AFFO, not `GP/A`.
2. **GICS Financials Override for Hidden `SIC 7389` Payment Networks (3 tickers):**
   - **`V`**, **`MA`** (`X60`), **`PYPL`** (`Y60`) — file under `SIC 7389` (*Business Services*), NOT `6000–6999`! Exclude under GICS Financials rule (`PYPL` definitely excluded because customer funds inflate Total Assets; `V`/`MA` optionally testable in a separate asset-light software/network study, excluded from default core `GP/A`).
3. **Optional / Sensitivity-Check Exclusion — Regulated Utilities (`SIC 4911, 4931, 4932`, 8 tickers):**
   - `AEP`, `ED`, `EXC`, `SRE`, `XEL` (`U60H`), `DUK`, `NEE`, `SO` (`X60`). Keep in broad universe *only* if sector-neutralized z-scoring is used; exclude if cross-sectional unadjusted `GP/A` is ranked (rate-regulated low-margin asset base always sits at bottom decile). Note `RSG`, `WM` (`SIC 4953` Refuse Systems) are industrial waste operators, **not** regulated utilities.

---

## 5. Rule-Based Target Universe Blueprint (350–500 Liquid US-GAAP Equities)

### 5.1 Recommended Construction Math (Path A: S&P 500 Core + Verified Semi/AI-Infra Sleeve)

As of December 2026, the **S&P 500** contains **500 companies** (**503–505 security lines** accounting for dual-class shares), including **77 Financials** securities and **30 Real Estate (REIT)** securities.

| Step | Rule | Delta | Running Count |
| --- | --- | ---: | ---: |
| 1 | Start with S&P 500 constituents (Dec 2026) | — | ~503–505 lines (500 companies) |
| 2 | Deduplicate dual-class shares (keep higher-ADDV share class, e.g. `GOOGL`, `FOXA`, `BRK.B` N/A) | −3 to −5 | **500** |
| 3 | Drop GICS Financials (banks, insurers, brokers, asset mgrs, `V`/`MA`/`PYPL`, card lenders; approx. 77 lines minus ~1–2 dual-class) | −75 to −77 | ~423–425 |
| 4 | Drop GICS Real Estate / REITs (`SIC 6798` + real estate services) | −30 | ~393–395 |
| 5 | Drop any `20-F` filers, active pending cash-buyout targets (e.g., `NSC`), and unbridged CIK reorgs (e.g., `SYY` until bridged to `0000096021`) | −2 to −5 | **~388–393** |
| 6 | **Add verified non-S&P-500 US-GAAP semi / AI-infra sleeve** from `semi_us_gaap_sleeve.csv` (`yes` + optional `conditional`, excluding names already in S&P 500 such as `NVDA`, `AMD`, `INTC`, `AVGO`, `MRVL`, `MU`, `SNDK`*, `WDC`, `STX`, `P`, `NTAP`, `AMAT`, `LRCX`, `KLAC`, `TER`, `KEYS`, `SNPS`, `CDNS`, `TXN`, `ADI`, `NXPI`, `QCOM`, `MCHP`, `ON`, `MPWR`, `SWKS`, `ANET`, `CSCO`, `FFIV`, `DELL`, `HPE`, `SMCI`, `VRT`*, `APH`, `TEL`, `GLW`, `JBL`, `FLEX`, `PWR`, `ETN`, `CIEN`*) | +~35–45 | **~425–438** |
| 7 | Optional: add verified liquid non-S&P-500 `U80`/`Y60` growth/software names (`SNOW`, `NET`, `MDB`, `ZS`, `TEAM`, `ALAB`, `CRDO`, `CLS`, `FN`, etc.) passing liquidity gate (60d median ADV ≥ $25M, market cap ≥ $2B) | +~15–30 | **~440–468** |

*(\*Check exact live S&P 500 membership programmatically at build time; Q2–Q4 2026 confirmed additions include `MRVL`, `FLEX` [Jun 2026], `P`/Everpure, `BE`, `ILMN` [Sep 2026], `TWLO` [Oct 2026], `OKTA` [Nov 2026], `LNG`, `ROIV` [eff. Dec 21, 2026]; confirmed deletions include `TAP`, `TTD`, `BLDR` [Sep 2026], `KVUE`, `WBD` [Oct–Nov 2026], `ARE`, `MOS` [eff. Dec 21, 2026].)*

**Why Path A beats extending `U80 + X60 + U60H` by hand:**
- Hits **~425–468** liquid US-GAAP equities squarely inside the **350–500** target with zero hand-picking bias.
- Point-in-time-extensible (track S&P 500 additions/deletions + EDGAR `15-12G`/`DEFM14A` quarterly).
- **Survivorship bias caveat still applies** if using today's Dec 2026 S&P 500 snapshot for pre-2026 backtests — must state explicitly per `AGENTS.md` / `RISK_POLICY.md`, and keep delisted tickers (`QRVO`, `ANSS`, `CFLT`, `EA`, `ROKU`) in historical research snapshots!

### 5.2 Reproducible Programmatic Construction & CIK-Resolution Recipe

```python
# Pseudocode / exact build pipeline (uses only public SEC EDGAR, polite <=5 req/s + User-Agent):
# 1. Load candidate ticker list (S&P 500 Dec 2026 snapshot + semi_us_gaap_sleeve.csv[include_v1=='yes'])
#    + manual CIK bridge table: {"SYY": ["0002134688", "0000096021"], "P": ["0001474432"]}
# 2. Fetch https://www.sec.gov/files/company_tickers_exchange.json
#    - Require ticker present on {"Nasdaq", "NYSE", "NYSE Arca", "NYSE American", "CBOE"}
#    - Prefer equity primary CIK (if duplicate ticker, reject OTC/warrant/preferred)
# 3. For each CIK, fetch https://data.sec.gov/submissions/CIK{cik:010d}.json
#    - REQUIRE at least one 10-K (last 420d) AND one 10-Q (last 180d)  [fail closed vs 20-F/40-F/6-K]
#    - REJECT if 15-12G / 15-12B / 15-15D filed after latest 10-Q       [deregistered equity]
#    - FLAG/REJECT active DEFM14A / PREM14A within 365d pending review   [avoid merger-arb targets]
#    - Do NOT reject on 25-NSE alone (often matured bonds!)
#    - REJECT if 6000 <= int(sic) <= 6999 OR gics_sector in {"Financials", "Real Estate"}
#    - Optionally FLAG SIC in {4911, 4931, 4932} (regulated utilities) for sector-neutralization
# 4. Fetch https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json
#    - REQUIRE facts["us-gaap"] exists with USD Assets from form in {"10-K","10-Q"} <= 180d old
#    - ALWAYS read facts["us-gaap"] ONLY (never mix facts["ifrs-full"] for CLS / TEAM!)
#    - Compute GP via fallback: GrossProfit -> Revenue - CostOfRevenue/CostOfGoodsAndServicesSold
#    - Log fresh-start / M&A flags (WOLF pre-2025-09-29; WDC/SNDK 2025-02-24; HON/HONA 2026-06-29;
#      SWKS/QRVO 2026-10-05; SNPS/ANSS 2025-07-17; KMB/KVUE 2026-11-02; SYY/JRD 2026-12-16)
# 5. Apply liquidity gate on trailing 60 trading days (Alpaca IEX/SIP bars, paper-only):
#    - Core universe: median ADDV >= $25M, close >= $5, >= 252 trading days (or explicit IPO flag)
#    - Optional small-cap semi sleeve: relax ADDV >= $5M (captures AEHR, MXL, AOSL, NVTS, AAOI, COHU, PLAB)
```

---

## 6. Verified US Semi + AI-Infra / Hardware Sub-Sleeve (`semi_us_gaap_sleeve.csv`)

**Total rows: 84** (`10-K/10-Q` US-GAAP `USD` only; `20-F` names strictly separated in Section 3.1):
- **Core pure-play semi / memory / WFE / EDA / OSAT (8 sub-sectors): 58 active** (`yes` + `conditional`), 3 pending M&A excluded (`SLAB`, `SYNA`, `VECO`).
- **Plus `Optical/Networking` (7) and `AI Infra/EMS` (16): 81 active** (`75 yes`, `6 conditional`).

| Sub-Sector | `yes` | `cond` | `no` | Tickers (status in parens if not `yes`) |
| --- | ---: | ---: | ---: | --- |
| **AI/Compute** | 3 | 0 | 0 | `NVDA`, `AMD`, `INTC` |
| **Custom/Net** | 5 | 0 | 0 | `AVGO`, `MRVL`, `ALAB`, `CRDO`, `LSCC` |
| **Memory/Storage** | 6 | 0 | 0 | `MU`, `SNDK`, `WDC`, `STX`, `P` *(ex-`PSTG`)*, `NTAP` |
| **WFE/Test/Metrology** | 14 | 1 | 1 | `AMAT`, `LRCX`, `KLAC`, `TER`, `ONTO`, `KEYS`, `MKSI`, `ACLS`, `KLIC`, `FORM`, `AEIS`, `UCTT`, `ICHR`, `COHU`, `AEHR` *(cond)*, `VECO` *(no: `ACLS` target)* |
| **EDA** | 2 | 0 | 0 | `SNPS`, `CDNS` |
| **Analog/RF/MCU** | 16 | 1 | 2 | `TXN`, `ADI`, `NXPI`, `QCOM`, `MCHP`, `ON`, `MPWR`, `SWKS`, `MTSI`, `RMBS`, `CRUS`, `ALGM`, `SITM`, `DIOD`, `SMTC`, `AMBA`, `MXL` *(cond)*, `SLAB` *(no: `TXN` target)*, `SYNA` *(no: `ON` target)* |
| **Power/SiC** | 4 | 3 | 0 | `POWI`, `LFUS`, `VSH`, `VICR`, `AOSL` *(cond)*, `NVTS` *(cond)*, `WOLF` *(cond: Ch.11 fresh-start 2025-09-29)* |
| **OSAT/Materials** | 3 | 0 | 0 | `AMKR`, `ENTG`, `PLAB` |
| **Optical/Networking** | 6 | 1 | 0 | `ANET`, `CSCO`, `FFIV`, `CIEN`, `COHR`, `LITE`, `AAOI` *(cond)* |
| **AI Infra/EMS** | 16 | 0 | 0 | `DELL`, `HPE`, `SMCI`, `VRT`, `APH`, `TEL`, `GLW`, `CLS`, `FN`, `JBL`, `FLEX`, `SANM`, `MOD`, `NVT`, `PWR`, `ETN` |
| **TOTAL** | **75** | **6** | **3** | **84 rows (81 active US-GAAP; 58 pure-play semi/storage/WFE/EDA/OSAT)** |

*Price-only / excluded from v1 `10-Q` (do NOT put in `semi_us_gaap_sleeve.csv`):* `TSM`, `ASML`, `ARM`, `GFS`, `STM`, `UMC`, `ASX`, `NVMI`, `CAMT`, `SIMO` (+ bonus `TSEM`, `IMOS`, `HIMX`).

---

## 7. Cut / Keep / Rename / Add Recommendations (for a New Config — Do NOT Mutate Historical Specs!)

> Per `AGENTS.md` Rule 3 & repo conventions (`U80`, `X60`, `U60H`, `Y60` were fixed pre-fetch for specific specs): **do NOT edit historical `config/u80`, `config/x60`, `config/h6`, or `config/y60` in place.** Create a **new versioned config** (e.g., `config/u450/` + `config/semi_us/`):

1. **Cut (hard removes):** `QRVO` (delisted), `CFLT` (delisted), `EA` (delisted), `ROKU` (delisted), `ANSS` (delisted), `SLAB` (pending `TXN`), `SYNA` (pending `ON`), `VECO` (pending `ACLS`), `BILL` (pending TPG), `NSC` (pending `UNP`).
2. **Rename (CIK-preserving):** `PSTG` → `P` (CIK `0001474432`).
3. **Quarantine from v1 `10-Q` fundamental ranker (keep price-only for momentum / benchmark tracking):** `TSM`, `ASML`, `ARM`, `GFS`, `STM`, `UMC`, `NVMI`, `ASX`, `CAMT`, `SIMO`, `TSEM`, `IMOS`, `HIMX`, `SE`, `BABA`, `JD`, `PDD`, `BIDU`, `NIO`, `SPOT`.
4. **Exclude from `GP/A` ranker (keep separate Financials/REIT sleeve if ever researched):** all 24 `SIC 6000–6999` tickers + `V`, `MA`, `PYPL`. Optionally sector-neutralize or exclude 8 regulated utilities (`AEP`, `DUK`, `ED`, `EXC`, `NEE`, `SO`, `SRE`, `XEL`).
5. **Bridge / Flag before using history:** `SYY` (bridge `0002134688` ↔ `0000096021`), `WOLF` (break at `2025-09-29`), `CLS` & `TEAM` (`us-gaap` only — ignore `ifrs-full`), `LIN` & `SLB` (compute `GP = Rev - COGS`), `KLAC` (10:1 split `2026-06-11`), `HON` (1:2 reverse split + `HONA`/`SOLS`), `WDC`/`SNDK` (`2025-02-24`), `INTC` (Altera/govt stake), `SMCI` (ICFR flag).
6. **Add immediately to Semi/AI-Infra sleeve:** `SNDK`, `KEYS`, `PLAB`, plus the **31 clean active `SEMI_ADD` names** (25 `yes`: `ACLS`, `KLIC`, `FORM`, `COHU`, `ICHR`, `UCTT`, `MKSI`, `AEIS`, `ALGM`, `CRUS`, `DIOD`, `SMTC`, `SITM`, `POWI`, `AMBA`, `VSH`, `VICR`, `LFUS`, `FFIV`, `TEL`, `FLEX`, `SANM`, `MOD`, `NVT`, `PWR`; 5 liquidity-gated `conditional`: `AEHR`, `MXL`, `AOSL`, `NVTS`, `AAOI`; 1 fresh-start `conditional`: `WOLF`).
7. **Scale to 425–468:** Backfill remaining non-financial/non-REIT S&P 500 constituents programmatically via the recipe in Section 5.2 (and confirm `SOLS`, `HONA`, `FDXF`, `VSNT`, `BE`, `LNG`, `ROIV`, `WAT` as desired).
