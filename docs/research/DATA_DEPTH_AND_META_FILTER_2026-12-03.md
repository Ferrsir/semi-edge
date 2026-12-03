# Data depth, cost and a strategy collection

Assessment dated 2026-12-03, issue #234. Prices below are public vendor statements checked on
this date, not account entitlement checks or purchase commitments. No new vendor is approved
for SEMI-EDGE ingestion by this memo. Owner preference: compare quality first, budget undecided.
The spending recommendation is conditional and no subscription is changed.

My recommendation is to build a small, frozen collection and test one transparent abstaining
filter before exploring a large strategy zoo. The filter has to earn its complexity on future
data. Our previous failed strategies remain failed; they can inform exploratory development
but cannot supply a fresh confirmation sample by relabeling their old holdouts.

## What more data could change

| Dimension | What it can resolve | What it cannot resolve by itself |
|---|---|---|
| Longer history | More distinct rate, volatility and bear-market regimes; more training periods | Old markets are not identical to today's; regime-weighting choices can themselves overfit |
| More symbols | Cross-sectional breadth, independent-sector checks and more event coverage | Highly correlated symbols/events do not provide that many independent observations |
| Point-in-time membership and delisted securities | Survivorship/selection bias in a stock-universe test | Does not create edge; current hand-picked universes remain labelled biased until replaced prospectively |
| Accurate splits, dividends, symbol mappings | Consistent prices, stops and fair total-return benchmarks | Split-adjusted price returns are not total returns; never splice adjustment conventions |
| Daily to 5-minute/1-minute bars | Less ambiguous stop/target timing and missing-bar execution | OHLC bars still do not reveal within-bar ordering or whether a quoted price was fillable |
| Trades and consolidated NBBO | Observed spreads, quote age, adverse selection and more plausible entry/exit costs | A midpoint is not an execution; latency, available size and order type still matter |
| L2/L3 order book | Depth/imbalance research, queue and market-impact modelling | One venue is not the entire fragmented market; depth does not establish our fill priority |
| Point-in-time earnings/fundamentals | Event-time information and earnings revisions known at the decision | A current historical response is not proof of what was available then |

These implications are methodological judgment. In this project, short-horizon candidates
have been cost-sensitive and some minute data have missing coverage. Better quotes could change
estimated execution costs and hence findings; they could also show costs worse than assumed.
The correct comparison freezes signals, periods and gates, varies only the cost/data treatment,
and reports both versions. More expensive data does not turn an unfavourable test into a pass.

## Current vendor facts and budget implications

Alpaca's individual Trading API table lists Basic as free and Algo Trader Plus at **$99/month**.
Both list stock history since 2016. Plus adds consolidated real-time exchange coverage and
higher request limits; Basic real-time equities are IEX and historical access excludes the
latest 15 minutes. Thus the paid tier does not, by itself, buy history before 2016. Verify the
account's actual historical SIP access before spending; slower, delayed acquisition can be
sufficient for offline studies. Source: [official Alpaca plan table](https://docs.alpaca.markets/us/docs/about-market-data-api).

Alpaca's [historical feed documentation](https://docs.alpaca.markets/in-giftcity/docs/historical-stock-data-1)
distinguishes a single-exchange IEX feed from consolidated SIP. A feed change can alter volume,
VWAP and signals; an IEX study and a SIP study are different experiments. Current SEMI-EDGE
specifications use SIP. We must not quietly replace it to save money.

Alpha Vantage publicly states a standard **25 requests/day** and premium plans without daily
limits. Faster acquisition helps operations, but does not make a current earnings-history
response point-in-time. Our PEAD acquisition has a frozen window and first-valid response
policy; paying for a plan does not authorize refetching/replacing accepted responses.
Source: [official Alpha Vantage premium page](https://www.alphavantage.co/premium/).

Databento advertises historical usage-based pricing by GB and separately licensed subscriptions,
with bars, BBO/trades and book-depth products. Obtain a quote for the exact US-equities dataset,
symbols, dates, schema and usage before comparing it with Alpaca. The initial/default pricing
page displays CME products: its displayed futures subscription price is **not** a US-equities
quote. Source: [official Databento pricing](https://databento.com/pricing).

On one $5,000 account, $99/month is $1,188/year, **23.76% of starting capital**, before other
expenses. That is fixed platform-cost arithmetic (`99 * 12 / 5000`), not a forecast or trading
return hurdle based on compounding. If the data supports multiple accounts or separate research,
allocate costs explicitly and still disclose the full expense. A positive gross backtest can
be economically unattractive after this cost. A $300/month research budget is $3,600/year;
it should be justified as a research expense rather than silently omitted from account results.

## Recommended order of spending

1. Use existing verified Alpaca caches for daily baseline engineering. Audit gaps/provenance and
   obtain missing required symbols through the existing adapter; no paid upgrade is needed
   merely to run unit tests or replay old bars already stored.
2. For intraday evaluation, prioritize consolidated quotes around the **frozen candidate trade
   times**, including rejected/unfillable events, to measure spread/quote-age uncertainty. Set
   sampling before outcomes. Compare observed cost distributions with fixed stress assumptions.
3. For multi-day stock strategies, prioritize point-in-time membership, delistings, corporate
   actions and event availability timestamps before more granular ticks.
4. Buy full book-depth data only for a preregistered microstructure hypothesis whose required
   information cannot be represented by trades/NBBO. Include storage, compute, cleaning and
   licensing costs. It is not the first purchase for a daily SMA/ATR baseline.

At $0–$100/month, first verify what the existing plan/cache supports, and use targeted acquisitions.
At $100–$300/month, reserve the incremental budget for a clearly scoped, quoted data experiment;
do not assume a broader subscription gives a better result. Any new source still needs a
prospective source/normalization spec and adapter validation under AGENTS.md before ingestion.

## How we would measure the value of an upgrade

Freeze one strategy/version and a data audit that excludes PnL. On a prespecified comparison
sample measure coverage, missing intervals, revisions, spread/size, disagreement in triggers,
ambiguous fills and execution-cost sensitivity. Separate three questions: did the input change
the signal; did it change only the assumed fill; did it change the confidence interval or gate?
Do not count a finer representation of the same day as independent new trading days.

Only after that audit should the reviewed experiment compute outcomes, with old/new methods
side by side and unchanged gates. Keep previously read periods labelled exploratory. The new
meta-filter protocol is [strategy_collection_meta_v1](../specifications/strategy_collection_meta_v1.md).
