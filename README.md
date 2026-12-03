# NSE All At Once

A Python package to download NSE (National Stock Exchange of India) historical data for multiple equity/futures symbols and indices, cache candles locally in SQLite, and calculate daily technical indicators.

## Installation

Run in Command Prompt:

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


STOCK = symbols.fo()["symbol"].tolist()[:5]
INDEX=symbols.indices()["symbol"].tolist()[:10]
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
    final_df = pd.concat(data, ignore_index=True)
    final_df = add_daily_indicators(final_df)
    print(final_df.tail(5))
else:
    print("No historical data returned.")
```



```python
import asyncio
from nselocaldb import download_live_ohlcv

live_df = asyncio.run(
    download_live_ohlcv(
        stock_symbols=["RELIANCE", "TCS", "HDFCBANK"],
        index_names=["NIFTY 50", "NIFTY BANK"],
        include_indices=True,
        max_concurrent=8,
        verbose=True
    )
)

print(live_df)
```

