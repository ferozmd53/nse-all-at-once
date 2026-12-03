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

Stock rows use the same core column names and order as the historical DataFrame:
`symbol`, `series`, `date`, `open`, `high`, `low`, `close`, `volume`, `value`,
`deliverable`, `deliverable_percent`, `vwap`, and `trades`. The `close` field
contains the current last traded price for this intraday snapshot, not a final
end-of-day close. Additional columns contain `record_type`, status, and timestamps.
Raw JSON payloads are not included in the returned DataFrame. Index rows use
`series="INDEX"`; index `volume` and other stock-only fields remain blank.

The function first tries NSE's bulk NIFTY 500 equity feed for requested stocks,
then tries individual quote requests only for symbols missing from the bulk
response. NSE may still reject quote requests with HTTP 403; rejected symbols
are reported in the verbose output and are not fabricated.

- `market_phase`: `PREOPEN`, `LIVE`, or `CLOSED` (the phase label only; no
  pre-open auction values are fetched).
- `data_status` identifies the quote snapshot type.
- `market_data_time` is the source timestamp when NSE supplies one;
  `retrieved_at` is the local fetch time.
- During market hours, quote OHLCV fields are a current-day snapshot, not a
  finalized daily candle. After close, use `download_market_historical()`
  as the final historical source and compare on `symbol`, `series`, and
  `date`.

Snapshots are appended to the separate SQLite table
`live_ohlcv_snapshots`. Historical `candles` and `coverage` tables are
not read, modified, or invalidated by this function.
