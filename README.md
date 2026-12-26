# NSE All At Once

A Python package to download NSE historical daily and intraday OHLCV data, cache candles locally in SQLite, and calculate daily technical indicators.

## Quick Command Guide

Run in Command Prompt:

**1. Uninstall the existing version**

```bat
#Restored commit: 1af4b499a1cd1a6a2c21f45e04d84776b17cab95
#Restored commit: 76dc00e79709ecf5c4c5f508700055c7767c7234
pip uninstall nselocaldb -y
pip install --upgrade --no-cache-dir git+https://github.com/ferozmd53/nse-all-at-once.git
```

## Download stock and index history and live indicators


```python
import time
from datetime import datetime
from nselocaldb import symbols
from nselocaldb import download_all_timeframes

STOCK = symbols.fo()["symbol"].tolist()[1:3]
INDEX = symbols.indices()["symbol"].tolist()[0:10]

print("STOCK COUNT:", len(STOCK))
print("INDEX COUNT:", len(INDEX))

items = STOCK + INDEX
intervals=["1d"]#["1m", "5m", "15m", "1h", "1d", "1w"]
df = download_all_timeframes(
    items=items,
    start="01-01-1990",
    end="03-12-2026",
    intervals=intervals,
    cache_path="nse_history_cache.sqlite3",
    verbose=True
)

if df is not None and not df.empty:
#    print("\nLATEST INDICATORS FOR EACH SYMBOL AND TIMEFRAME:")

#    print(df.groupby(["symbol", "interval"]).tail(1).to_string(index=False))
    latest = df.groupby(["symbol", "interval"]).tail(1)
    signals = latest[(latest["NADA_buy"].eq("BUY") & latest["NAD_below"].eq("below"))| (latest["NADA_sell"].eq("SELL") & latest["NAD_above"].eq("above"))]
    print("\nSIGNALS ONLY:")
    print(signals.to_string(index=False) if not signals.empty else "No signals now.")
else:
    print("No historical data returned.")
