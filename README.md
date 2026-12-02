# NSE All At Once

A Python package to download NSE (National Stock Exchange of India) historical data for multiple equity/F&O symbols and indices, and to retrieve NSE symbol and index lists.

## Installation

Run this command in Windows Command Prompt. It installs or updates the package directly from GitHub:

\`\`\`bat
C:\Python313\python.exe -m pip install --upgrade --no-cache-dir git+https://github.com/ferozmd53/nse-all-at-once.git
\`\`\`

To force-reinstall the latest GitHub version:

\`\`\`bat
C:\Python313\python.exe -m pip install --force-reinstall --no-cache-dir git+https://github.com/ferozmd53/nse-all-at-once.git
\`\`\`

After installation, restart IDLE, Jupyter, or the Python application before importing the updated package.

## 1. Get NSE symbol lists

The \`symbols\` class provides these methods:

| Method | Returns |
|---|---|
| \`symbols.fo()\` | Symbols listed in NSE pre-open F&O data |
| \`symbols.all()\` | Symbols listed in NSE pre-open ALL data |
| \`symbols.indices()\` | All index names returned by NSE's official allIndices API |
| \`symbols.nifty50()\` | Constituents of NIFTY 50 |
| \`symbols.banknifty()\` | Constituents of NIFTY BANK |
| \`symbols.nifty500()\` | Constituents of NIFTY 500 |

### Get all NSE index names

The \`indices()\` method calls the official NSE endpoint:

\`https://www.nseindia.com/api/allIndices\`

\`\`\`python
from nselocaldb import symbols

# Get all NSE index names
df = symbols.indices()

print(df.to_string(index=False))

# Use the names as a Python list
index_names = df["symbol"].tolist()

print(index_names)
\`\`\`

The returned DataFrame has one column named \`symbol\`. These are index names, not the individual stocks that make up each index.

### Get F&O symbols

\`\`\`python
from nselocaldb import symbols

df = symbols.fo()

print(df.to_string(index=False))

fo_symbols = df["symbol"].tolist()
print(fo_symbols)
\`\`\`

### Get all pre-open market symbols

\`\`\`python
from nselocaldb import symbols

df = symbols.all()

print(df.to_string(index=False))
\`\`\`

### Get index constituents

These methods return the stock constituents of the selected indices, not the index names:

\`\`\`python
from nselocaldb import symbols

print(symbols.nifty50())
print(symbols.banknifty())
print(symbols.nifty500())
\`\`\`

## 2. Download historical data for symbols

The \`download_historical()\` function downloads historical security data for a list of NSE symbols.

\`\`\`python
import asyncio
import pandas as pd

from nselocaldb import symbols
from nselocaldb.historical import download_historical

# Get the first 10 futures symbols
syms = symbols.fo()["symbol"].tolist()[:10]

# Download historical data
result = asyncio.run(
    download_historical(
        symbols=syms,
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
\`\`\`

Dates must use \`DD-MM-YYYY\`.

## 3. Download historical data for all NSE indices

You can pass the names returned by \`symbols.indices()\` directly to \`download_index_historical()\`. This downloads history for every index name returned by the NSE API.

\`\`\`python
import asyncio
import pandas as pd

from nselocaldb import symbols
from nselocaldb.historical import download_index_historical

# Get all index names from NSE
index_names = symbols.indices()["symbol"].tolist()

print(f"Found {len(index_names)} NSE indices")

# Download historical data for all returned indices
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
dataframes = [df for df in result if df is not None and not df.empty]

if dataframes:
    final_df = pd.concat(dataframes, ignore_index=True)
    print(final_df)
else:
    print("No index data returned.")
\`\`\`

If you only want selected indices, pass a fixed list instead:

\`\`\`python
index_names = [
    "NIFTY 50",
    "NIFTY BANK",
    "NIFTY FINANCIAL SERVICES",
    "NIFTY IT"
]
\`\`\`

The main index columns are:

| Column | Description |
|---|---|
| \`index_name\` | NSE index name |
| \`date\` | Trading date |
| \`open\` | Opening value |
| \`high\` | Day's high value |
| \`low\` | Day's low value |
| \`close\` | Closing value |

If NSE supplies additional fields, the result may also include volume, turnover, PE, PB, and dividend yield.

Dates must use \`DD-MM-YYYY\`. The index downloader splits long date ranges into one-year requests and combines the results.

## Repository

[https://github.com/ferozmd53/nse-all-at-once](https://github.com/ferozmd53/nse-all-at-once)
