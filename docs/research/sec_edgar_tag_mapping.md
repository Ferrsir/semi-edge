# SEC EDGAR Schema & US-GAAP Tag-Mapping Verification (`factor_ranker_v1`)

**Verified on:** `2026-12-19` UTC via direct HTTP requests to `www.sec.gov` and `data.sec.gov` using `User-Agent: SemiEdgeResearch/0.1 research@example.com`.  
**Artifacts inspected (scratch only):** `2026q1.zip` (85,259,424 B; `Last-Modified: Mon, 13 Apr 2026 13:07:34 GMT`; 671.7 MB unpacked), bundled `readme.htm`, FSDS landing page HTML, `company_tickers.json`, `companyfacts` + `submissions` JSONs for `NVDA`, `AMD`, `MU`, `TXN`, `JPM`, and `submissions` JSONs for `AVGO`, `AMAT`, `KLAC`, `CDNS`, `TSM`, `ASML`, `STM`, `ARM`, `UMC`, `ASX`.

---

## 1. Official Endpoints, Availability & Fair-Access Policy

### 1.1 Bulk Financial Statement Data Sets (FSDS)
- **Landing page:** `https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets` (`HTTP 200`, lists **71** quarterly ZIPs from `2009q1.zip` through `2026q3.zip`).
- **Archive URL (unchanged, still active):** `https://www.sec.gov/files/dera/data/financial-statement-data-sets/{YYYY}q{N}.zip`
  - Verified live statuses on `2026-12-19`:
    - `2025q4.zip`: `HTTP 200`, 65,830,170 B (`Last-Modified: Tue, 13 Jan 2026 17:46:09 GMT`)
    - `2026q1.zip`: `HTTP 200`, 85,259,424 B (`Last-Modified: Mon, 13 Apr 2026 13:07:34 GMT`) — largest quarter (calendar-year 10-Ks)
    - `2026q2.zip`: `HTTP 200`, 60,419,016 B (`Last-Modified: Wed, 19 Aug 2026 01:09:50 GMT`)
    - `2026q3.zip`: `HTTP 200`, 65,148,008 B (`Last-Modified: Wed, 07 Oct 2026 18:26:03 GMT`)
    - `2026q4.zip`: `HTTP 404` (not yet published; Q4 ends `2026-12-31`, published ~mid-January)
- **Gotchas:**
  - `readme.htm` is bundled **inside** each ZIP; `.../financial-statement-data-sets/readme.htm` returns `HTTP 404`.
  - `2009q1.zip` is header-only (0 data rows); actual data begins `2009q2.zip` (`2009-04-15`).
  - Quarter assignment is by filing cutoff date ("after the last business day of the quarter -> next quarterly posting"). In `2026q1.zip`, `filed` spans `20260102..20260331`.

### 1.2 Complementary REST JSON Endpoints (`data.sec.gov`)
- `https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json` — full XBRL history across **all** facts (primary statements **and** footnotes/cover-page DEI).
- `https://data.sec.gov/submissions/CIK{cik:010d}.json` — entity metadata (`sic`, `fiscalYearEnd`, `stateOfIncorporation`, `tickers`, `exchanges`, recent filings).
- `https://www.sec.gov/files/company_tickers.json` — current ticker-to-CIK map (773 KB; **not point-in-time** — survivorship/ticker-reuse risk for backtests!).

### 1.3 SEC Fair-Access Rules
- **Rate limit:** Max **10 requests/second** per source IP aggregated across all EDGAR hostnames (`www.sec.gov` + `data.sec.gov`). Throttle client to **<= 6–8 req/s** (e.g., `>= 0.15 s` spacing) and avoid unbounded concurrency. Exceeding the cap triggers temporary IP throttling/block (typically ~10 min timeout).
- **Mandatory `User-Agent` header:** Descriptive app/company name + contact email, e.g. `User-Agent: SemiEdge <owner-configured-contact-email>` (configured via env/config, never hardcoded fake credentials or default `python-requests`/`curl` strings, which trigger `HTTP 403`).
- **Scope note:** In production, prefer bulk quarterly FSDS ZIPs for ingestion (few requests, reproducible archives, includes `pre.txt` statement location) and cache locally. Use `companyfacts` for targeted verification or cover-page `dei:EntityCommonStockSharesOutstanding`.

---

## 2. Verified FSDS Schema (`2026q1.zip`)

All four data files are UTF-8, tab-delimited (`\t`), `\n`-terminated, lowercase headers, **unscaled "as-filed" values**.

| File | Unpacked Size | Rows (`2026q1`) | Cols | Primary Key |
|---|---:|---:|---:|---|
| `sub.txt` | 1.86 MB | 6,169 | 36 | `(adsh)` |
| `tag.txt` | 19.69 MB | 91,794 | 9 | `(tag, version)` |
| `num.txt` | 559.38 MB | 3,690,955 | 10 | `(adsh, tag, version, ddate, qtrs, uom, segments, coreg)` |
| `pre.txt` | 90.57 MB | 733,134 | 10 | `(adsh, report, line)` |

### 2.1 `sub.txt` (36 columns)
Columns in exact header order:  
`adsh`, `cik`, `name`, `sic`, `countryba`, `stprba`, `cityba`, `zipba`, `bas1`, `bas2`, `baph`, `countryma`, `stprma`, `cityma`, `zipma`, `mas1`, `mas2`, `countryinc`, `stprinc`, `ein`, `former`, `changed`, `afs`, `wksi`, `fye`, `form`, `period`, `fy`, `fp`, `filed`, `accepted`, `prevrpt`, `detail`, `instance`, `nciks`, `aciks`.

Key fields for `factor_ranker_v1`:

| Column | Type / Format | Null? | Key Semantics & Verified Gotchas |
|---|---|---|---|
| `adsh` | `VARCHAR(20)` `nnnnnnnnnn-nn-nnnnnn` | No | PK; joins `num.txt` and `pre.txt`. Archive URL strips dashes. |
| `cik` | `NUMERIC(10)` | No | Stored **unpadded** in TSV (e.g., `2488`, `97476`, `19617`); zero-pad to 10 digits for API calls. |
| `sic` | `NUMERIC(4)` | Yes | As-of filing date (e.g., `3674` semis, `6021` banks). |
| `countryinc` | `VARCHAR(3)` | Yes | ISO country of incorporation — **can be blank** even for major FPIs (`ASML` has `countryinc=''`!). |
| `fye` | `VARCHAR(4)` `mmdd` | Yes | **Rounded to nearest month-end** in FSDS (e.g., `AMD` = `1231` vs `1226` in `submissions`; `MU` = `0831` vs `0902`). |
| `form` | `VARCHAR(10)` | No | Top forms in `2026q1`: `10-K` (4,262), `10-Q` (972), `20-F` (372), `40-F` (112), `6-K` (71), `S-1` (70), `S-1/A` (59), `10-K/A` (47), `F-1` (34), `S-4/A` (32), `10-Q/A` (30), `10-KT` (8), `20-F/A` (8), `6-K/A` (6). |
| `period` | `DATE` `YYYYMMDD` | No | Balance-sheet date, **rounded to nearest month-end** (unlike exact `end` in `companyfacts`). |
| `fy` | `YEAR` `YYYY` | Yes | Fiscal year focus (`2026` for NVDA's `2026-01-25` 10-K). |
| `fp` | `VARCHAR(2)` | Yes | Observed in `2026q1`: `FY` (4,831), `Q2` (377), `Q1` (353), `Q3` (331), `''` (277). Never rely on `fp` alone for period length; use `qtrs` + `ddate`. |
| `filed` | `DATE` `YYYYMMDD` | No | **No hyphens** (unlike `YYYY-MM-DD` in `companyfacts`). After-hours submissions (>17:30 ET) receive next business day `filed` (e.g. `AMD` `accepted=2026-02-03 18:15:00.0` -> `filed=20260204`; `MU` `accepted=2026-03-18 19:00:00.0` -> `filed=20260319`). |
| `accepted` | `DATETIME` | No | Readme says `19` chars `yyyy-mm-dd hh:mm:ss`, **actual TSV has 21 chars with `.0`** (e.g. `2026-02-25 16:42:00.0`). Parse flexibly. |
| `prevrpt` | `BOOL` `0`/`1` | No | Only **1 of 6,169** rows in `2026q1` had `prevrpt=1` (a `10-K`, **none** of the 47 `10-K/A` or 30 `10-Q/A`). **Never** rely on `prevrpt` to detect amendments/restatements. |
| `nciks` / `aciks` | `INT` / space-sep | No / Yes | Multi-registrant filings (`nciks > 1`); pair with `num.coreg == ''`. |

### 2.2 `num.txt` (10 columns)
Columns: `adsh`, `tag`, `version`, `ddate`, `qtrs`, `uom`, `segments`, `coreg`, `value`, `footnote`.

| Column | Type / Format | Null? | Key Semantics & `2026q1` Distribution |
|---|---|---|---|
| `adsh`, `tag`, `version` | `VARCHAR(20/256/20)` | No | Joins `sub` & `tag`. Standard tags: `us-gaap/2025`, `ifrs/2025`, etc. Custom tags: `version == adsh`. |
| `ddate` | `DATE` `YYYYMMDD` | No | Period end date, **rounded to nearest month-end**. |
| `qtrs` | `INT` | No | `0`=instant (1,778,875), `4`=annual/12m (1,546,875), `1`=3m (208,109), `2`=6m YTD (78,414), `3`=9m YTD (77,950); rare odd values (`5`..`15`, 553 rows total) -> reject/exclude. |
| `uom` | `VARCHAR(20)` | No | Top: `USD` (3,036,784), `pure` (265,901), `shares` (231,216), `EUR` (42,094), `CAD` (41,845), `GBP` (21,626). **CRITICAL:** EPS uses `uom='USD'` in FSDS (14,735 rows, 0 `USD/shares`!), vs `uom='USD/shares'` in `companyfacts`! |
| `segments` | `VARCHAR(1024)` | Yes | Concatenated XBRL axis/member pairs (e.g., `EquityComponents=RetainedEarnings;`). **59.2% (`2,185,031 / 3,690,955`) are non-empty!** Must filter `segments == ''`. |
| `coreg` | `VARCHAR(256)` | Yes | Co-registrant/guarantor/subsidiary entity (e.g., `OhioPowerCompany`). **1.21% (`44,515 / 3,690,955`) are non-empty!** Must filter `coreg == ''`. |
| `value` | `NUMERIC(28,4)` | Yes | Unscaled raw value (full USD/shares, max 4 decimals). **139,723 rows are NULL/empty** -> drop before casting. |
| `footnote` | `VARCHAR(512)` | Yes | Superscript footnote text on rendered statement page. |

### 2.3 `tag.txt` (9 columns) & `pre.txt` (10 columns)
- **`tag.txt`:** `tag`, `version`, `custom`, `abstract`, `datatype`, `iord` (`I`/`D`), `crdr` (`C`/`D`), `tlabel`, `doc`.
  - `2026q1`: 91,794 rows (`custom=1`: 83,919 [91.4%]). Standard taxonomy prefixes observed: `us-gaap` (6,058: `us-gaap/2025` 4,058, `us-gaap/2024` 1,670, `us-gaap/2026` 330), `ifrs` (1,765: `ifrs/2025` 1,076, `ifrs/2024` 689 — **note `ifrs/`, NOT `ifrs-full/`!**), `us-gaap-ebp` (37, Form `11-K` employee benefit plans), `srt` (12), `dei` (3).
- **`pre.txt`:** `adsh`, `report`, `line`, `stmt`, `inpth`, `rfile` (`H`/`X`), `tag`, `version`, `plabel`, `negating`.
  - `2026q1`: 733,134 rows. `stmt`: `CF` (230,586), `BS` (225,435), `IS` (132,977), `EQ` (96,185), `CI` (21,150), `UN` (20,946), `SI` (4,651), `''` (1,204). `negating=1`: 113,599 (display sign only; `NUM` holds XBRL sign). `inpth=1`: 52,774 (parenthetical).
  - Note: `plabel` varies freely across filers (e.g., `MU` labels `GrossProfit` as `"Gross margin"`, in USD dollars).

### 2.4 FSDS vs `companyfacts` JSON — Critical Differences

| Dimension | FSDS (`num.txt` + `sub.txt`) | `companyfacts` JSON |
|---|---|---|
| Scope | Primary rendered statements + page footnotes only | All XBRL facts (incl. footnotes & DEI cover page) |
| EPS `uom` | **`USD`** (verified: 14,735 consolidated rows) | **`USD/shares`** |
| Period date | `ddate` = `YYYYMMDD`, **rounded to month-end** | `end` = `YYYY-MM-DD`, **exact fiscal date** |
| Start date | Absent — inferred via `qtrs` (`0,1,2,3,4`) | Explicit `start` date (exact day count) |
| `filed` format | `YYYYMMDD` + `accepted` timestamp | `YYYY-MM-DD` (no `accepted` time) |
| `dei:EntityCommonStockSharesOutstanding` | Effectively absent (only **12 rows** in `2026q1`) | Present for all 5 spot-check filers |
| `segments` / `coreg` | Explicit columns, filter `== ''` | Pre-filtered to untagged/non-dimensional contexts |
| Statement type (`BS`/`IS`/`CF`) | Present via `pre.txt` (`stmt`) | Absent |

---

## 3. Production Ordered US-GAAP XBRL Tag Fallback Hierarchy

**Mandatory resolution rule:** Evaluate **per `(cik, ddate, qtrs)`** (never per company across all history!). Example: `NVDA` used `RevenueFromContractWithCustomerExcludingAssessedTax` in FY2019–FY2022, dual-tagged it with `Revenues` in FY2020–FY2022, then **reverted solely to `Revenues`** from FY2023 onward. Picking one tag company-wide would silently drop FY2023–FY2026 or FY2015–FY2018.

Always require: `custom == 0`, `version.startswith("us-gaap/")` (except explicit `dei/` cover-page lookup in `companyfacts`), `segments == ""`, `coreg == ""`, `value IS NOT NULL`. Store `source_tag` + `source_uom` alongside every extracted metric for auditability.

### 3.1 `Revenue` (`qtrs in {1, 2, 3, 4}`, `uom == 'USD'`, `iord == 'D'`)
1. `RevenueFromContractWithCustomerExcludingAssessedTax` *(primary post-2018 ASC 606 tag; used by `AMD`, `MU`, `TXN`, `ARM`)*
2. `RevenueFromContractWithCustomerIncludingAssessedTax` *(ASC 606 variant; used by e.g. `STM`)*
3. `Revenues` *(broad total; primary for `NVDA` pre-2018 & FY2023+ and transition years)*
4. `SalesRevenueNet` *(legacy pre-2018 ASC 605 tag; `AMD`, `MU`, `TXN` pre-2018)*
5. `SalesRevenueGoodsNet` *(legacy goods-only fallback when `SalesRevenueNet` absent; note `AMD` FY2017 reported `SalesRevenueGoodsNet = $5,329M`)*
6. `SalesRevenueServicesNet` *(only if `SalesRevenueGoodsNet` absent — never sum both without checking `pre.txt` totals)*
- **Financial-firm caution (do NOT add to industrial fallback silently):** Banks (`SIC 6021`, e.g. `JPM`) report `RevenuesNetOfInterestExpense` (`= InterestIncomeExpenseNet + NoninterestIncome` = `$182,447M` for JPM FY2025). Exclude banks/financials from industrial revenue/margin factors, or keep `RevenuesNetOfInterestExpense` strictly inside a separate financial-sector mapping.

### 3.2 `CostOfRevenue` / `COGS` & `GrossProfit` (`qtrs in {1, 2, 3, 4}`, `uom == 'USD'`, `iord == 'D'`)
**COGS priority:**
1. `CostOfRevenue` *(`NVDA`; `TXN` through FY2022/2023-Q2)*
2. `CostOfGoodsAndServicesSold` *(`AMD` FY2017+, `MU`, `TXN` FY2023+)*
3. `CostOfGoodsSold` *(legacy pre-2018; `AMD` pre-2018)*
4. `CostOfServices` *(service/software-only fallback)*
- **Hard ban:** Do **NOT** include `CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization`! In FY2025, `AMD` reports both `CostOfGoodsAndServicesSold = $17,487M` and `...ExcludingD&A = $16,456M`; substituting the latter would **overstate Gross Profit by $1,031M (+6.01%)**.

**GrossProfit resolution (for `GP/A`):**
1. Direct reported `GrossProfit` *(verified present on primary `IS` for `NVDA`, `AMD`, `MU`, `TXN` — exact match to `Revenue - COGS` to `$0` in FY2025/FY2026)*.
2. Derived `Revenue - COGS` **only** when both `Revenue` and `COGS` exist for the exact same `(cik, ddate, qtrs, filed_date)` window (and cross-check `abs(derived - reported) <= max($1M, 0.005 * abs(reported))` when both exist).
- **Financial firms (`JPM`, SIC `6000–6999` / banks, insurers, broker-dealers):** `COGS` and `GrossProfit` **do not exist**. Fail closed: output `NULL`/`NaN` with reason `NO_GROSS_PROFIT_FINANCIAL` — **never** default `COGS = 0` (which would fabricate `GP/A = Revenues / Assets`).

### 3.3 `Assets` (`qtrs == 0`, `uom == 'USD'`, `iord == 'I'`)
1. `Assets` *(universal across all 5 spot-check filers including `JPM`)*
- Reject `Assets <= 0` or `NULL`.

### 3.4 `EarningsPerShareDiluted` (`qtrs in {1, 2, 3, 4}`, `iord == 'D'`)
- **UOM rule:** `uom == 'USD'` in **FSDS `num.txt`**; `uom == 'USD/shares'` in **`companyfacts` JSON**. Reject all other currencies (`CAD`, `EUR`, `CNY`, etc.).
- **Hierarchy (do NOT mix silently!):**
  1. `EarningsPerShareDiluted` *(mandatory primary series; record `eps_basis = "diluted"`)*
  2. `EarningsPerShareBasicAndDiluted` *(only when company explicitly combines both lines; record `eps_basis = "basic_and_diluted"`)*
  3. **Do NOT silently fall back to `EarningsPerShareBasic`** in a diluted EPS series (e.g., `NVDA` FY2026: Diluted `4.90` vs Basic `4.93`; `AMD` FY2025: `2.65` vs `2.67`). Expose `EarningsPerShareBasic` only as a separate column with explicit `eps_basis = "basic"`.

### 3.5 `InventoryNet` (`qtrs == 0`, `uom == 'USD'`, `iord == 'I'`)
> **Schema correction verified:** `InventoriesNet` is **NOT** a standard US-GAAP XBRL tag (**0 rows** in `2026q1.zip`, including custom tags!). The official FASB tag is singular **`InventoryNet`** (**4,515** consolidated rows in `2026q1.zip`).

1. `InventoryNet` *(verified for `NVDA`, `AMD`, `MU`, `TXN`)*
2. Do **NOT** use component tags (`InventoryFinishedGoodsNetOfReserves`, `InventoryRawMaterials`, `InventoryWorkInProcess`) as total inventory (they are footnote sub-components, not totals).
- **Non-inventory firms** (software/EDA/fabless IP/banks like `JPM`): output `NULL` with reason `NO_INVENTORY_REPORTED` — **never** coerce missing inventory to `0`.

### 3.6 Shares Outstanding (Separate Instant vs Flow Concepts!)
Never mix point-in-time share count (market cap / BVPS) with weighted-average shares (EPS denominator).

- **A. Point-in-time ending shares (`qtrs == 0`, `uom == 'shares'`, `iord == 'I'`):**
  1. `CommonStockSharesOutstanding` *(present in FSDS for `NVDA`, `AMD`, `MU`, `ASML`, `STM`; **absent** in FSDS for `TXN` and `JPM`!)*
  2. `dei:EntityCommonStockSharesOutstanding` *(cover-page share count — use from `companyfacts` JSON as fallback; practically absent in FSDS `num.txt`, only 12 rows in `2026q1.zip`)*
  - **Hard ban:** Do **NOT** fall back to `CommonStockSharesIssued`! `TXN` FY2025 reports `CommonStockSharesIssued = 1,741,000,000` (includes ~832M treasury shares!) vs `~909M` basic / `913M` diluted shares — a **~1.9× error**!
- **B. Weighted-average diluted shares (`qtrs in {1, 2, 3, 4}`, `uom == 'shares'`, `iord == 'D'`):**
  1. `WeightedAverageNumberOfDilutedSharesOutstanding` *(verified for all 5 filers: `NVDA`, `AMD`, `MU`, `TXN`, `JPM`)*
  2. `WeightedAverageNumberOfShareOutstandingBasicAndDiluted` *(only when combined; label basis explicitly; note singular `Share`!)*
  - Keep `WeightedAverageNumberOfSharesOutstandingBasic` as a separate column (never silently mix into diluted).

---

## 4. Deterministic Accounting & Point-in-Time (PIT) Rules

### 4.1 Consolidated Row Filtering
Keep a `num.txt` row **iff**:
1. `sub.form IN ('10-K', '10-Q', '10-K/A', '10-Q/A')` (see §4.6; note `10-KT`/`10-QT` transition reports are excluded in v1 unless explicitly handled for FYE changes)
2. `num.segments == ''` AND `num.coreg == ''` (consolidated parent only; eliminates 59.2% + 1.21% of rows in `2026q1.zip`)
3. `tag.custom == 0` AND `tag.version.startswith('us-gaap/')`
4. `num.value IS NOT NULL` AND finite
5. `num.uom == 'USD'` (monetary & FSDS EPS) or `num.uom == 'shares'` (share counts); (`'USD/shares'` only when reading `companyfacts` JSON)
6. Optional statement guard via `pre.txt` (joined on `adsh, tag, version`): require `stmt IN ('BS', 'IS', 'CF')` and `inpth == '0'` if resolving ambiguous tags. Note `pre.negating` describes display polarity only; verify raw `num.value` sign (`COGS`, `Revenue`, `Assets`, `InventoryNet` are positive for all 5 spot-checked filers).

### 4.2 Standalone Quarters (`qtrs=1`) vs YTD Subtraction
- For `Q1`: take `qtrs == 1` directly (`fp == 'Q1'`).
- For `Q2`, `Q3`: **prefer** reported standalone `qtrs == 1` (same `ddate`, `adsh`). Only if missing, derive:
  - `Q2 = Q2_YTD(qtrs=2) - Q1(qtrs=1)` (same fiscal year, same metric tag family)
  - `Q3 = Q3_YTD(qtrs=3) - Q2_YTD(qtrs=2)` (fallback `Q3_YTD - (Q1 + Q2)`)
- **Rounding tolerance:** Because filers round tables to `$1M`, `Q1 + Q2` can differ from `Q2_YTD` by `$1M`. Verified real case: `NVDA` FY2027 `Q1 ($81,615M) + Q2 ($96,221M) = $177,836M` vs `Q2_YTD = $177,837M` (`-$1M` rounding diff!). Never fail on `±$1M`; fail/flag if `abs(diff) > max($2M, 0.002 * abs(YTD))`.
- **PIT timestamp for derived values:** `derived.filed_date = max(component_filed_dates)` (and `max(component_accepted)`).
- **Never subtract YTD EPS or weighted-average diluted shares** (`qtrs=2 - qtrs=1` is mathematically invalid for ratios/averages!). Only derive additive dollar flows (`Revenue`, `COGS`, `GrossProfit`).

### 4.3 `Q4` Derivation (Never Rely on Standalone Q4 Post-2020)
SEC amended Reg S-K Item 302(a) (2020), removing mandatory standalone Q4 tables from 10-Ks. Verified empirically:
- `NVDA`: last standalone Q4 in 10-K was `2018-01-28`; `AMD`: `2020-12-26`; `TXN`: `2020-12-31`.

**Rule:**
- Derive `Q4 = FY(qtrs=4) - Q3_YTD(qtrs=3)` (fallback `FY - (Q1 + Q2 + Q3)` only if `Q3_YTD` absent).
- **`Q4.filed_date` = the 10-K `filed_date`** (and `accepted` timestamp) — **NEVER** backdated to Q3 or to `ddate`!
- Fail closed (`NULL`) if `Q3_YTD` is missing or belongs to a different fiscal year (e.g., FYE change or missing history), or if `Q4` derives from incompatible tags with conflicting accounting definitions.

**Verified FY2025/FY2026 Q4 arithmetic (`USD` millions, earliest filed):**

| Ticker | Fiscal Year | Period Span (days) | Q1 | Q2 | Q3 | Q3 YTD | FY (10-K) | Derived Q4 | Q4 `filed_date` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `NVDA` | FY2026 | `2025-01-27..2026-01-25` (363d) | 44,062 | 46,743 | 57,006 | 147,811 | 215,938 | **68,127** | `2026-02-25` |
| `AMD` | FY2025 | `2024-12-29..2025-12-27` (363d) | 7,438 | 7,685 | 9,246 | 24,369 | 34,639 | **10,270** | `2026-02-04` |
| `MU` | FY2025 | `2024-08-30..2025-08-28` (363d, 52w) | 8,709 | 8,053 | 9,301 | 26,063 | 37,378 | **11,315** | `2025-10-03` |
| `MU` | **FY2026** | `2025-08-29..2026-09-03` (**370d, 53w!**) | 13,643 | 23,860 | 41,456 | 78,959 | 133,188 | **54,229** (98d / 14w!) | `2026-10-09` |
| `TXN` | FY2025 | `2025-01-01..2025-12-31` (364d) | 4,069 | 4,448 | 4,742 | 13,259 | 17,682 | **4,423** | `2026-02-06` |

- Note `MU` FY2026 is a **53-week fiscal year** (Q4 = 14 weeks instead of 13 weeks, ~+7.7% extra selling days), yet FSDS still tags it `qtrs = 4` and rounds `2026-09-03` to nearest month-end (`20260831`). Track `period_days` when using `companyfacts` and flag 53-week fiscal years in YoY growth analysis.

### 4.4 Non-Calendar Fiscal Years & Month-End Rounding
All CIKs, SICs, and FYEs below verified live from `data.sec.gov/submissions/CIK*.json` (`2026-12-19`):

| Ticker | CIK | SIC | `submissions.fye` | FSDS `sub.fye` | Calendar Pattern |
|---|---|---:|---|---|---|
| `NVDA` | `0001045810` | `3674` | `0131` | `0131` | 52/53w ending last Sun of Jan (`2026-01-25` -> FSDS `20260131`) |
| `MU` | `0000723125` | `3674` | `0902` | `0831` | 52/53w ending Thu nearest Aug 31 (`2026-09-03`; Q2 `2026-02-26` -> FSDS `20260228`) |
| `AVGO` | `0001730168` | `3674` | `1101` | — *(not in Q1)* | 52/53w ending Sun nearest Oct 31 |
| `AMAT` | `0000006951` | `3674` | `1026` | — *(not in Q1)* | 52/53w ending last Sun of Oct |
| `KLAC` | `0000319201` | `3827` | `0630` | — *(not in Q1)* | Jun 30 FYE |
| `AMD` | `0000002488` | `3674` | `1226` | `1231` | 52/53w ending last Sat of Dec (`2025-12-27` -> FSDS `20251231`) |
| `TXN` | `0000097476` | `3674` | `1231` | `1231` | Calendar year Dec 31 |
| `CDNS` | `0000813672` | `7372` | `1231` | — *(not in Q1)* | Calendar year Dec 31 (EDA software) |

- **Join rule:** Always align fundamentals cross-sectionally by **`filed_date <= as_of_date`** (NOT by calendar quarter or `fy`/`fp`), picking the **latest `ddate` known as of `as_of_date`**. Never compare `NVDA`'s `FY2026` label directly to `AMD`'s `FY2026` label (`NVDA FY2026` ends Jan 2026, ~11 months earlier than `AMD FY2026`!).

### 4.5 Restatements, Amendments & Strictly First-Filed PIT Rule
For a PIT backtest, **do NOT overwrite** historical facts with later `10-K/A`, `10-Q/A`, or comparative prior-year columns from newer filings.
- **Deduplication key:** `(cik, ddate, qtrs, canonical_metric)` (for FSDS; use `(cik, start, end, canonical_metric)` or normalized rounded month-end `ddate` + `qtrs` for `companyfacts`).
- **Keep rule (as-first-known PIT):** Order by `(filed ASC, accepted ASC, adsh ASC, tag_priority ASC)` and keep the **first** row. For optional "as-of `t` restated" mode (if ever needed in a future spec), filter `filed <= t` first and take the *latest* `filed` — never peek past `t`.
- **Do NOT drop `10-K/A` or `10-Q/A` blindly** if no prior original `10-K`/`10-Q` exists for that period; simply let `ORDER BY filed ASC` select the original when present and the earliest filing otherwise.
- **After-hours execution alignment:** Treat a filing with `filed = D` as tradable at **`D` open** only if `accepted` is before market open (09:30 ET), else **`D+1` open**. Because `AMD` (`2026-02-03 18:15` -> `filed=20260204`) and `MU` (`2026-03-18 19:00` -> `filed=20260319`) already bump `filed` to the next business day after 17:30 ET, using **`accepted_date_et` vs 09:30 ET** (or conservatively `filed_date + 1 trading day`) prevents same-day lookahead on morning filings like `TXN` (`2026-02-06 11:07:00.0`, intraday!).

**Real restatement / revision examples verified in `companyfacts`:**
- **`JPM` `10-Q/A` (London Whale restatement):** Q1 2012 `Revenues` (`2012-01-01..2012-03-31`) was **`$26,712M`** on `2012-05-10` (`10-Q`), restated to **`$26,052M`** on `2012-08-09` (`10-Q/A`), and carried forward as **`$26,052M`** on `2013-05-08` (`10-Q`).
- **`AMD` comparative restatement (ASC 606):** Q1 2017 `GrossProfit` (`2017-01-01..2017-04-01`) was **`$331M`** in `2017-05-08` `10-Q` and `2018-02-27` `10-K`, revised to **`$378M`** in `2018-05-03` `10-Q` onward.
- **`MU` comparative revision:** FY2020 `InventoryNet` (`2020-09-03`) was **`$5,607M`** in `2020-10-19` `10-K` and `2021-01-08` `10-Q`, revised to **`$5,373M`** from `2021-04-01` `10-Q` onward.
- **`NVDA` precision/rounding change:** FY2014 `Revenues` (`2014-01-26`) was `$4,130,162,000` in 2014/2015 `10-K`, rounded to `$4,130,000,000` in 2016 `10-K`.

### 4.6 Foreign Private Issuers (FPIs) — Explicit v1 Exclusion Rule
Verified live via `submissions` + `2026q1.zip`:

| Ticker | CIK | SIC | `stateInc` / `countryinc` | Forms | `2026q1` Taxonomy / UOM |
|---|---|---:|---|---|---|
| `TSM` | `0001046179` | `3674` | `''` / *(not in Q1)* | `6-K` (annual `20-F` in Q2) | Excluded (`20-F`/`6-K`) |
| `ASML` | `0000937966` | `3559` | `''` / `''` (**blank!**) | `20-F`, `6-K` | `us-gaap/2025`, **`EUR`** |
| `STM` | `0000932787` | `3674` | `P7` / `NL` | `20-F`, `6-K` | `us-gaap/2025`, **`USD`** |
| `ARM` | `0001973239` | `3674` | `X0` / `GB` | `20-F`, `6-K` | `us-gaap/2025`, **`USD`** |
| `UMC` | `0001033767` | `3674` | `F5` / *(not in Q1)* | `6-K` (annual `20-F` in Q2) | Excluded (`20-F`/`6-K`) |
| `ASX` | `0001122411` | `3674` | `F5` / *(not in Q1)* | `20-F`, `6-K` | Excluded (`20-F`/`6-K`) |

- **Why naive filters fail:** Filtering only on `version.startswith('ifrs')` or `uom != 'USD'` or `countryinc != 'US'` **leaks `STM` and `ARM`** (both file `us-gaap/2025` in `USD`!) and misses blank `countryinc` (`ASML`).
- **Exact v1 exclusion rule:** Accept **only** `sub.form IN ('10-K', '10-Q', '10-K/A', '10-Q/A')` **AND** `tag.version.startswith('us-gaap/')` **AND** `num.uom IN ('USD', 'shares')`. This deterministically excludes all `20-F`, `20-F/A`, `40-F`, `6-K`, `6-K/A` FPIs (including `TSM`, `ASML`, `STM`, `ARM`, `UMC`, `ASX`) plus IFRS and non-USD filers.

---

## 5. Spot-Check Verification: 5 Real Filers (`2026q1.zip` + `companyfacts`)

| Ticker (CIK, SIC, FYE) | Latest Filing in `2026q1` (`filed` / `accepted`) | Primary Revenue Tag & Value | COGS Tag / GP Tag & Value | Assets & GP/A | Diluted EPS (`uom`: FSDS / API) | Inventory (`InventoryNet`) | Shares (PIT / Wtd Dil.) |
|---|---|---|---|---|---|---|---|
| **`NVDA`** (`0001045810`, `3674`, `0131`) | `10-K` FY2026 `ddate=20260131` (`20260225` / `16:42`) | `Revenues`: `$215,938M` *(reverted from ASC 606 tag after FY22!)* | `CostOfRevenue`: `$62,475M` / `GrossProfit`: `$153,463M` | `$206,803M` / **`0.7421`** | `EarningsPerShareDiluted`: `4.90` (`USD` / `USD/shares`) | `$21,403M` | `CommonStockSharesOutstanding`: `24,304M` / `24,514M` |
| **`AMD`** (`0000002488`, `3674`, `1226`/`1231`) | `10-K` FY2025 `ddate=20251231` (`20260204` / `02-03 18:15`) | `RevenueFromContractWithCustomerExcludingAssessedTax`: `$34,639M` | `CostOfGoodsAndServicesSold`: `$17,487M` / `GrossProfit`: `$17,152M` | `$76,926M` / **`0.2230`** | `EarningsPerShareDiluted`: `2.65` (`USD` / `USD/shares`) | `$7,920M` | `CommonStockSharesOutstanding`: `1,630M` / `1,636M` |
| **`MU`** (`0000723125`, `3674`, `0902`/`0831`) | `10-Q` Q2 FY2026 `ddate=20260228` (`20260319` / `03-18 19:00`) | `RevenueFromContractWithCustomerExcludingAssessedTax`: Q2 `$23,860M`, YTD `$37,503M` (FY26 `$133,188M`) | `CostOfGoodsAndServicesSold`: YTD `$12,102M` / `GrossProfit` (labeled `"Gross margin"`): YTD `$25,401M` (FY26 `$107,504M`) | Q2 `$101,509M` (FY26 `$195,888M` / **`0.5488`**) | `EarningsPerShareDiluted`: Q2 `12.07`, YTD `16.68` (FY26 `74.33`) | Q2 `$8,267M` (FY26 `$10,372M`) | `CommonStockSharesOutstanding`: `1,128M` / Q2 `1,142M` |
| **`TXN`** (`0000097476`, `3674`, `1231`) | `10-K` FY2025 `ddate=20251231` (`20260206` / `11:07`) | `RevenueFromContractWithCustomerExcludingAssessedTax`: `$17,682M` | `CostOfGoodsAndServicesSold`: `$7,599M` *(switched from `CostOfRevenue` in FY23)* / `GrossProfit`: `$10,083M` | `$34,585M` / **`0.2915`** | `EarningsPerShareDiluted`: `5.45` (`USD` / `USD/shares`) | `$4,804M` | **No `CommonStockSharesOutstanding`** (only `Issued=1,741M` trap & `dei` in API!) / `913M` |
| **`JPM`** (`0000019617`, `6021`, `1231`) | `10-K` FY2025 `ddate=20251231` (`20260213` / `16:20`) | `RevenuesNetOfInterestExpense`: `$182,447M` (`NII $95,443M + NonII $87,004M`) | **NONE** (`NO_GROSS_PROFIT_FINANCIAL`) | `$4,424,900M` / **`NULL` (undefined)** | `EarningsPerShareDiluted`: `20.02` (`USD` / `USD/shares`) | **NONE** (`NULL`) | Not in FSDS (`2,696.2M` in API) / `2,781.5M` |

---

## 6. High-Severity Implementation Checklist (Gotchas)
1. **EPS `uom` split:** FSDS `num.txt` uses `USD`; `companyfacts` JSON uses `USD/shares`.
2. **Inventory tag name:** Use `InventoryNet`, **not** `InventoriesNet` (0 rows in FSDS).
3. **Never filter `segments` or `coreg` lazily:** 59.2% of `2026q1.zip` `num.txt` rows are dimensional (`segments != ''`) and 1.21% are co-registrants (`coreg != ''`).
4. **Never drop `us-gaap` check or rely on `countryinc` for FPIs:** Require `form IN ('10-K', '10-Q', '10-K/A', '10-Q/A')` to exclude `STM` (`20-F`, `us-gaap`, `USD`), `ARM` (`6-K`, `us-gaap`, `USD`), and `ASML` (`countryinc=''`, `EUR`).
5. **Resolve tags per `(cik, ddate, qtrs)`**, not globally per company (`NVDA` reverted to `Revenues`; `TXN` switched to `CostOfGoodsAndServicesSold`).
6. **Ban `CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization`** (`AMD` +6.01% GP error) and **`CommonStockSharesIssued`** (`TXN` ~1.9× share error).
7. **Always derive `Q4 = FY - Q3_YTD`** with `filed_date = 10-K filed_date`; allow `±$1M` rounding tolerance (`NVDA` FY27).
8. **Ignore `sub.prevrpt` for PIT:** Observed 1/6,169 rows (0 amendments flagged). Use `ORDER BY filed ASC, accepted ASC, adsh ASC` for strictly first-filed PIT values.
9. **Parse `sub.accepted` flexibly:** Actual length is 21 chars (trailing `.0`), vs 19 chars in `readme.htm`.
10. **Handle `JPM`/financials & software firms by failing closed** (`NULL` + reason code), never defaulting missing `COGS`, `GrossProfit`, or `InventoryNet` to `0`.
