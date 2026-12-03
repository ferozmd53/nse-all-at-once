# NSE All At Once

A Python package to download NSE historical daily and intraday OHLCV data, cache candles locally in SQLite, and calculate daily technical indicators.

## Quick Command Guide

Run in Command Prompt:

**1. Uninstall the existing version**

```bat
pip uninstall nselocaldb -y
pip install --upgrade --no-cache-dir git+https://github.com/ferozmd53/nse-all-at-once.git
```

## Download stock and index history

Use one function for stocks, indices, or a mixed list. The package automatically selects the correct NSE historical-data endpoint.

```python
import asyncio
import pandas as pd
from nselocaldb import download_market_historical
from nselocaldb import symbols
from nselocaldb import add_daily_indicators
from nselocaldb import download_intraday_historical

STOCK = symbols.fo()["symbol"].tolist()[:5]
items = STOCK + ["NIFTY 50", "NIFTY BANK"]

result = asyncio.run(
    download_market_historical(
        items=items,
        start="01-01-2016",
        end="29-06-2026",
        verbose=False
    )
)

data = [df for df in result if df is not None and not df.empty]
if data:
    final_df = add_daily_indicators(pd.concat(data, ignore_index=True))
    print(final_df.tail(5))
else:
    print("No historical data returned.")
df = download_intraday_historical(
    items=["INDHOTEL", "RELIANCE"],
    start="01-12-2026",
    intervals=["1m", "5m", "15m", "1h"],
    verbose=True
)

print(df.to_string(index=False))
```

## Download intraday OHLCV candles

NSE charting historical data is available through `download_intraday_historical()`. It supports 1-minute, 5-minute, 15-minute and 1-hour candles. Intraday candles are stored in separate `intraday_candles` and `intraday_coverage` tables in the same SQLite file; the existing daily `candles` and `coverage` tables are not modified.

The function looks up the NSE charting scripcode for each symbol, creates the date-based Base64 token required by NSE, requests the charting endpoint using browser-compatible HTTP, and returns a clean combined DataFrame. Supported intervals use NSE's seconds values: 60 (1m), 300 (5m), 900 (15m) and 3600 (1h). The response timestamps are converted from milliseconds to Asia/Kolkata time.

```python
from nselocaldb import download_intraday_historical

intraday_df = download_intraday_historical(
    items=["INDHOTEL", "RELIANCE"],
    start="01-12-2026",
    intervals=["1m", "5m", "15m", "1h"],
    verbose=True
)

print(intraday_df.to_string(index=False))
```

To get only one timeframe:

```python
five_minute_df = intraday_df[intraday_df["interval"] == "5m"]
```

Output columns:

`symbol, interval, date, open, high, low, close, volume`

The default date range is the previous five calendar days through the current time. Dates without a timezone are interpreted as Asia/Kolkata. Use `segment="IDX"` for NSE indices.

**Important:** This is the historical-candle downloader only. It does not yet connect to the live WebSocket or build live candles. Live streaming requires validating the current NSE WebSocket message format and subscription handshake before volume and OHLC can be aggregated safely. NSE charting endpoints and access rules may change; request failures are printed when `verbose=True`.
