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
    print(final_df)
else:
    print("No historical data returned.")
```

You can also pass a single stock or index name:

```python
items = ["NIFTY 50"]
```

The returned DataFrames stay in the same order as the names supplied in `items`.
