# NSE All At Once

A Python package to download NSE (National Stock Exchange of India) historical data for multiple equity/futures symbols and indices.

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
STOCK=symbols.fo()["symbol"].tolist()[:5]
print(STOCK)
INDEX=symbols.indices()["symbol"].tolist()[:10]
print(INDEX)
# Stocks, indices, or both in the same list
items = ["RELIANCE", "HDFCBANK", "NIFTY 50", "NIFTY BANK"]

result = asyncio.run(
    download_market_historical(
        items=items,
        start="20-06-2026",
        end="29-06-2026",
        verbose=False
    )
)

data = [df for df in result if df is not None and not df.empty]

if data:
    final_df = pd.concat(data, ignore_index=True)
    print(final_df.head(2))
else:
    print("No historical data returned.")
```

You can also pass a single stock or index name:

```python
items = ["NIFTY 50"]
```

The returned DataFrames stay in the same order as the names supplied in `items`.

## SQLite cache (prevents repeated downloads)

SQLite caching is enabled by default for `download_market_historical()`.

- The first run downloads the requested stock/index date ranges and saves the candles in `nse_history_cache.sqlite3`.
- Later runs read already-cached dates from SQLite and download only date ranges that are not cached.
- The database is created in the Python program's current working directory and is reused between runs.
- Keep the SQLite file if you want to keep your downloaded history. Deleting it clears the local cache.

To choose another database file:

```python
download_market_historical(
    items=items,
    start="20-06-2026",
    end="29-06-2026",
    cache_path=r"C:\\Users\\soiku\\Desktop\\nse_history_cache.sqlite3"
)
```

To deliberately bypass the cache and download fresh data:

```python
download_market_historical(
    items=items,
    start="20-06-2026",
    end="29-06-2026",
    use_cache=False
)
```

