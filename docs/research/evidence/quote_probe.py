"""Quote availability check (lead-lag plan, step 3): one minute of NBBO quotes on sample days.

Read-only market data. Prints counts and field names only; never prints credentials.
"""

from datetime import UTC, datetime

from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockQuotesRequest

from semiedge.config.settings import AppSettings

settings = AppSettings()
key, secret = settings.alpaca_credentials()
client = StockHistoricalDataClient(key, secret)
for symbol, day in (
    ("NVDA", "2019-03-05"),
    ("ASML", "2019-03-05"),
    ("NVDA", "2021-06-15"),
    ("SMCI", "2020-09-15"),
):
    start = datetime.fromisoformat(f"{day}T15:00:00").replace(tzinfo=UTC)
    end = start.replace(minute=1)
    try:
        resp = client.get_stock_quotes(
            StockQuotesRequest(symbol_or_symbols=symbol, start=start, end=end, feed="sip")
        )
        df = resp.df
        print(symbol, day, "quotes in one minute:", len(df), "columns:", list(df.columns)[:8])  # noqa: T201
    except Exception as exc:  # vendor text may carry URLs; print the type only
        print(symbol, day, "FAILED:", type(exc).__name__)  # noqa: T201
