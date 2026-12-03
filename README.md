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

Use one function for stocks, indices, or a mixed list. Stock daily OHLCV history is fetched from the NSE Charting API in one full-range request per symbol; index history continues to use the NSE index-history endpoint. The existing function interface, output columns, SQLite cache, and indicator calculations are preserved.

```python
import time
from datetime import datetime
from nselocaldb import symbols
from nselocaldb import download_all_timeframes

STOCK = symbols.fo()["symbol"].tolist()[1:3]
INDEX = symbols.indices()["symbol"].tolist()[0:3]

print("STOCK COUNT:", len(STOCK))
print("INDEX COUNT:", len(INDEX))

items = STOCK + INDEX

df = download_all_timeframes(
    items=items,
    start="01-01-1990",
    end="03-12-2026",
    intervals=["1m", "5m", "15m", "1h", "1d", "1w"],
    cache_path="nse_history_cache.sqlite3",
    verbose=True
)

if df is not None and not df.empty:
    print("\nLATEST INDICATORS FOR EACH SYMBOL AND TIMEFRAME:")
    print(
        df.groupby(["symbol", "interval"]).tail(1).to_string(index=False)
    )
else:
    print("No historical data returned.")ly the trading date. Use `include_indicators=False` to return raw OHLCV only.
