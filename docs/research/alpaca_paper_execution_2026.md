# 2026 Alpaca Paper Fractional & Execution Spec Verification

> Verified 2026-12-19 against Alpaca official docs, FINRA/SEC FY2026 fee schedules, and direct reads of `src/` in this repository.
>
> Fee sources: SEC §31 — <https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2> ($20.60 per million, from 2026-04-04); FINRA TAF — <https://www.finra.org/sites/default/files/2026-09/SR-FINRA-2026-020.pdf> (2026 rate/cap, held through 2028) and <https://www.finra.org/sites/default/files/2026-09/SR-FINRA-2026-021.pdf> (Q4 2026 pause). The CAT rate (`$0.000003`) has **no source cited yet**; re-verify before relying on it.

## 1. Critical Catch: `opg` Is Prohibited for Fractional Shares

- **Alpaca Rule:** Fractional / notional orders **MUST** use `time_in_force="day"`.
- **`opg` (Market-on-Open / Limit-on-Open), `cls`, `gtc`, `ioc`, and `fok` are NOT supported** for fractional quantities or `notional` orders. Submitting `time_in_force="opg"` with a fractional `qty` or `notional` returns HTTP `400`/`422`.
- **Impact on SEMI-EDGE:** Both `SimGateway` (`src/semiedge/broker/sim.py:26-30, 168-175, 491-497`) and ADR-019 use `order_type="limit", time_in_force="opg"` for whole-share opening entries. A fractional periodic (quarterly) rebalancer **cannot** use `opg` — it must submit `order_type="market"` or `"limit"` with `time_in_force="day"` during regular trading hours (e.g., short post-open buffer or midday window).

## 2. Fractional Share API Rules (`POST /v2/orders`)

| Rule | Verified 2026 Spec |
|---|---|
| Asset eligibility | Must check `asset.fractionable == true` via `GET /v2/assets/{symbol}` (`client.get_asset(sym)`). Never assume. |
| Sizing params | `qty` **OR** `notional` — mutually exclusive. Passing both yields `400 Bad Request`. |
| `notional` minimum | **$1.00 USD** minimum for buy entry orders. |
| Decimal precision | `notional`: max **2 decimal places**. `qty`: max **9 decimal places** (extras truncated). |
| Order types | `market`, `limit`, `stop`, `stop_limit` supported for fractional `day` orders. (Check Alpaca OMS when pairing `notional` with non-market types; `qty` is safest for `limit`/`stop`/`stop_limit`.) |
| Time in force | **`day` ONLY.** No `opg`, `cls`, `gtc`, `ioc`, `fok`. |
| Extended hours | Allowed only for fractional **`limit`** orders with `extended_hours=True` (`day` TIF). Keep `allow_extended_hours: false` per `config/risk.yaml:15`. |

## 3. Paper Trading Simulation vs. Live Account Specifics

| Topic | Paper Trading | Live / Notes |
|---|---|---|
| **Partial fills** | Simulated **~10% of the time** with a random partial size on eligible marketable orders; remaining qty stays open (`partially_filled` → `filled`). Order qty is **not** capped by live NBBO displayed size. | Real book liquidity applies; monitor via WebSocket `trade_updates`. |
| **SEC Section 31 fee** | **Not deducted** in paper. | Sell orders only: **$20.60 / $1,000,000** principal (effective Apr 4, 2026; was $0.00 prior in FY26). Rounded **up to nearest penny per fill/partial fill**. |
| **FINRA TAF** | **Not deducted** in paper. | Covered equity sells only: baseline 2026 rate **$0.000195/share**, cap **$9.79/trade** (up from $0.000166 / $8.30). Note: temporary **$0.00** pause Oct 1–Dec 31, 2026, resuming Jan 1, 2027. Rounded **up per fill/partial fill**. |
| **CAT fee** | **Not deducted** in paper. | Both buys & sells: **$0.000003 / executed equivalent share** (NMS equity: 1 share = 1 eq share; OTC: 0.01). |
| **Margin interest / borrow** | **Not applied** in paper. | Applies in live margin accounts. |
| **API rate limits** | Trading API: **200 req/min** per key (`429` on exceed). Basic (free) Market Data: **200 historical req/min**, **30 simultaneous equity WS symbols**. | Algo Trader Plus ($99/mo): up to 10,000 historical req/min, real-time SIP, unlimited WS. |
| **Market data feeds** | Free Basic tier: real-time **`IEX`** only (~2.5% of US volume). **`SIP`** is free & unrestricted **only when >15 min old**. Querying SIP inside the trailing 15-min window returns subscription error unless `feed=iex`. | Use historical SIP (>15 min delayed / EOD) for signals and `IEX` only if real-time quotes are needed without a paid plan. |
| **PDT rule ($25k)** | Applies to **margin** accounts with `< $25,000` equity: max **3 day trades** per rolling 5 business days (4+ triggers PDT flag). **Quarterly rebalancing does NOT trigger PDT** (positions are held ~1 quarter, never opened & closed same day). | Cash accounts are exempt from PDT (governed by T+1 settlement / GFV instead). |
| **Settlement** | **T+1** (trade date + 1 business day) for US equities/ETFs. | Matches `SimGateway.start_session()` T+1 logic. |
| **Cash vs. Margin paper** | All Alpaca accounts open as **margin** by default; accounts `>= $2,000` get margin/short capability (SEMI-EDGE forbids leverage & shorting in `config/risk.yaml:12-13`). | Paper accounts do not charge margin interest. |
| **`client_order_id` idempotency** | Up to **128 chars** on Alpaca; duplicate IDs are rejected to prevent double-orders on retry. | **SEMI-EDGE limit is stricter: `MAX_LENGTH = 48`** (`src/semiedge/execution/client_ids.py:19`, format `se1-{ns}-{code}-{YYYYMMDD}-{SYMBOL}-{attempt}`). Always reuse the same deterministic ID on retry. |

## 4. Universe Fractionability (`SPY, QQQ, SMH, SOXX, SHY` + Semis)

- Broad, liquid US ETFs (`SPY`, `QQQ`, `SMH`, `SOXX`, `SHY`) and major US-listed semiconductor equities are **generally** eligible for fractional trading on Alpaca, **but eligibility can change at any time** due to liquidity or clearing updates.
- **Required runtime guard:** Never hardcode a fractionable allowlist. Before building or submitting orders, query `client.get_asset(symbol)` (`GET /v2/assets/{symbol}`) and fail closed if `not (asset.status == "active" and asset.tradable and asset.fractionable)` (or fall back explicitly to whole shares only if spec allows).

```python
asset = client.get_asset(symbol)
if not (asset.tradable and asset.fractionable):
    raise ValueError(f"{symbol} is not fractionable (tradable={asset.tradable})")
```

## 5. How SEMI-EDGE Handles Whole vs. Fractional Shares Today

SEMI-EDGE is currently **100% integer whole-share only** across sizing, risk, gateway, and SIM:

| Module | Exact Lines | Current Behavior |
|---|---|---|
| `src/semiedge/risk/sizing.py` | Lines 6-8, 34-37, 99-107 | `SizingResult.shares: int`, `shares_by_risk: int`, `shares_by_allocation: int`. Uses `math.floor()` with `fractions.Fraction`. Sub-1-share budgets return `shares == 0`. |
| `src/semiedge/risk/manager.py` | Lines 112-113, 146-147, 160-168, 319-329 | `_whole()` enforces `type(value) is int`. Checks `proposed_shares`, `position.qty`, `order.remaining_qty` as positive ints. `R17_min_shares` rejects `approved_shares < 1` (`"size_below_one_share"`). `_floor_div()` (lines 116-120) floors R12/R13 to ints. |
| `src/semiedge/broker/gateway.py` | Lines 63-65, 79, 95 | `OrderRequest.qty: int`; `__post_init__` calls `_positive_int(self.qty, "qty")`. No `notional` field. `time_in_force` allows `Literal["opg", "day", "gtc"]` (line 81). No `AlpacaPaperGateway` exists yet. |
| `src/semiedge/broker/sim.py` | Lines 84, 93, 168-175, 200-203, 374-380, 491-497 | `_Order.filled_qty: int`, `_Position.qty: int`, no partial fills (line 21, 428). Supports simple `market` + `day`, `oco` + `day`, and `limit` + `opg` (ADR-019). Refuses fractional qty and any other TIF/order_type combo. |
| `src/semiedge/broker/sim.py` | Lines 133-155, 450-453 | Already models **T+1** cash settlement (`unsettled` settles in `start_session()`). |

**Bottom line for the quarterly rebalancer ticket:** Add a separate fractional/notional execution contract (or extend `OrderRequest` with explicit whole-vs-fractional validation) rather than weakening `RiskManager` or `SimGateway` integer invariants used by `momentum_v1`. Enforce `time_in_force="day"` and reject `opg` whenever `qty` is non-integer or `notional` is set.
