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
    items=items,
    start="01-12-2026",
    intervals=["1m", "5m", "15m", "1h"],
    verbose=True
)

print(df.to_string(index=False))
```
 OHLC can be aggregated safely. NSE charting endpoints and access rules may change; request failures are printed when `verbose=True`.
