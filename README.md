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

Dates must use `DD-MM-YYYY`.

## 2. Download historical data for NSE indices

Use `download_index_historical()` to download daily OHLC history for one or more NSE indices. It returns a list of DataFrames in the same order as the supplied index names.

```python
import asyncio
import pandas as pd

from nselocaldb.historical import download_index_historical

# NSE index names
index_names = [
    "NIFTY 50",
    "NIFTY BANK",
    "NIFTY FINANCIAL SERVICES",
    "NIFTY IT"
]

# Download index history
result = asyncio.run(
    download_index_historical(
        indices=index_names,
        start="02-12-2023",
        end="02-12-2024",
        max_concurrent=20,
        verbose=True
    )
)

# Combine the non-empty DataFrames
dataframes = [df for df in result if not df.empty]

if dataframes:
    final_df = pd.concat(dataframes, ignore_index=True)
    print(final_df)
else:
    print("No index data returned.")
```

The main index columns are:

| Column | Description |
|---|---|
| `index_name` | NSE index name |
| `date` | Trading date |
| `open` | Opening value |
| `high` | Day's high value |
| `low` | Day's low value |
| `close` | Closing value |

If NSE supplies additional fields, the result may also include volume, turnover, PE, PB, and dividend yield.

Dates must use `DD-MM-YYYY`. The index downloader splits long date ranges into one-year requests and combines the results.

## Repository

[https://github.com/ferozmd53/nse-all-at-once](https://github.com/ferozmd53/nse-all-at-once)
