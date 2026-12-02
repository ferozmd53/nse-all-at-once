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
from nselocaldb.historical import download_historical
from nselocaldb.historical import (
    download_historical,
    download_index_historical
)
# Get the first 10 futures symbols
syms = symbols.fo()["symbol"].tolist()[:10]

# Get all NSE index symbols
index_symbols = symbols.indices()["symbol"].tolist()

# Combine futures symbols and index symbols
all_symbols = syms + index_symbols

# Download historical data
result = asyncio.run(
    download_historical(
        symbols=all_symbols,
        start="20-06-2026",
        end="29-06-2026",
        verbose=True
    )
)

# Combine the non-empty DataFrames
dataframes = [df for df in result if df is not None and not df.empty]

if dataframes:
    final_df = pd.concat(dataframes, ignore_index=True)
    print(final_df)
else:
    print("No symbol data returned.")
```

## Repository

[https://github.com/ferozmd53/nse-all-at-once](https://github.com/ferozmd53/nse-all-at-once)
