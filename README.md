# NSE All At Once

A Python package to download NSE (National Stock Exchange of India) historical data for multiple equity/futures symbols and indices.

## Installation

Run these commands in Command Prompt or PowerShell:

```bash
pip uninstall nselocaldb -y
pip install --upgrade --no-cache-dir git+https://github.com/ferozmd53/nse-all-at-once.git
```

## 1. Download historical data for symbols

The `download_historical()` function downloads historical security data for a list of NSE symbols.

```python

import asyncio
import pandas as pd

from nselocaldb import symbols
from nselocaldb.historical import (
    download_historical,
    download_index_historical
)

START = "20-06-2026"
END = "29-06-2026"

# ---------------------------------
# 1. DOWNLOAD F&O STOCK HISTORY
# ---------------------------------

stock_symbols = symbols.fo()["symbol"].tolist()[:10]

print("\n========== F&O STOCK HISTORY ==========")

stock_result = asyncio.run(
    download_historical(
        symbols=stock_symbols,
        start=START,
        end=END,
        verbose=True
    )
)

stock_data = [
    df for df in stock_result
    if df is not None and not df.empty
]

index_symbols ="NIFTY 50"# symbols.indices()["NIFTY 50"].tolist()

print("\n========== NSE INDEX HISTORY ==========")

index_result = asyncio.run(
    download_index_historical(
        indices=index_symbols,
        start=START,
        end=END,
        max_concurrent=20,
        verbose=True
    )
)

index_data = [
    df for df in index_result
    if df is not None and not df.empty
]

# ---------------------------------
# 3. COMBINE ALL RESULTS
# ---------------------------------

all_data = stock_data + index_data

if all_data:
    final_df = pd.concat(all_data, ignore_index=True)

    print("\n========== FINAL DATA ==========")
    print(final_df.to_string(index=False))
    print("\nTotal rows:", len(final_df))
else:
    print("No historical data returned.")


[https://github.com/ferozmd53/nse-all-at-once](https://github.com/ferozmd53/nse-all-at-once)
