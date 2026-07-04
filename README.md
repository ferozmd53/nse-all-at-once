# NSE All At Once

A Python package to download NSE (National Stock Exchange) historical data for multiple symbols at once.

## Installation

```bash
pip uninstall nselocaldb -y
pip install --upgrade git+https://github.com/ferozmd53/nse-all-at-once.git

from nselocaldb import symbols
from nselocaldb.historical import download_historical
import asyncio
import pandas as pd

# Get futures symbols
syms = symbols.fo()["symbol"].tolist()[:10]

# Download data for all symbols
result = asyncio.run(
    download_historical(
        symbols=syms,
        start="20-06-2026",
        end="29-06-2026"
    )
)

# Combine results
final_df = pd.concat([df for df in result if not df.empty], ignore_index=True)
print(final_df)
