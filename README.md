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
from nselocaldb import download_live_ohlcv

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

## Daily indicators: Nadaraya-Watson Envelope + Constant Mirror

The package includes the two daily indicators ported from the supplied `NADARYA_D_HOUR_5MIN_v10.py` reference script:

1. **Nadaraya-Watson Envelope (NWE)** — daily NWE center line, upper/lower bands, and BUY/SELL crossing flags.
2. **Constant Mirror** — daily Constant Mirror value and the source script's `constant_mirror_sell` condition (daily open below Constant Mirror).

The defaults match the supplied script:

| Setting | Default |
| --- | ---: |
| NWE source | `open` |
| NWE repaint | `True` |
| NWE bandwidth | `3.0` |
| NWE multiplier | `1.0` |
| NWE window | `500` |
| Constant Mirror length | `5` |
| Constant Mirror multiplier | `1.4` |
| Constant Mirror smooth length | `1` |
| Constant Mirror threshold | `0.00` |

### Example

Apply the indicators after downloading daily candles. Indicator calculations run on the returned DataFrame and do not change or invalidate the SQLite cache.

```python
import asyncio
import pandas as pd
from nselocaldb import download_market_historical, add_daily_indicators

result = asyncio.run(
    download_market_historical(
        items=["RELIANCE", "HDFCBANK"],
        start="01-01-2016",
        end="29-06-2026",
        verbose=False
    )
)

frames = [df for df in result if df is not None and not df.empty]
if frames:
    daily_df = pd.concat(frames, ignore_index=True)
    daily_df = add_daily_indicators(daily_df)

    columns = [
        "symbol", "date", "open", "close",
        "nwe", "nwe_upper", "nwe_lower",
        "nwe_buy", "nwe_sell",
        "constant_mirror", "constant_mirror_sell"
    ]
    print(daily_df[[c for c in columns if c in daily_df.columns]].tail(20))
```

### Output columns

- `nwe`: NWE center line
- `nwe_upper`, `nwe_lower`: NWE bands
- `nwe_buy`, `nwe_sell`: Boolean NWE crossing signals
- `constant_mirror`: Constant Mirror line
- `constant_mirror_sell`: `SELL` when daily open is below Constant Mirror; otherwise blank

For a non-repainting NWE calculation, set `repaint=False`:

```python
daily_df = add_daily_indicators(daily_df, repaint=False)
```

**Important:** The default `repaint=True` deliberately follows the supplied script's two-sided, last-500-bars calculation. Historical NWE values within that calculation window can change when new daily candles arrive. Use `repaint=False` when you need a one-sided, non-repainting calculation. The two indicators are calculated separately for each symbol when the input DataFrame contains a `symbol` column.

## SQLite cache (prevents repeated downloads)

SQLite caching is enabled by default for `download_market_historical()`.

- The first run downloads the requested stock/index date ranges and saves the candles in `nse_history_cache.sqlite3`.
- Later runs read already-cached dates from SQLite and download only date ranges that are not cached.
- The database is created in the Python program's current working directory and is reused between runs.
- Keep the SQLite file if you want to keep your downloaded history. Deleting it clears the local cache.
- Adding or changing indicator calculations does not require downloading the raw candles again.

To choose another database file:

```python
download_market_historical(
    items=items,
    start="01-01-2016",
    end="29-06-2026",
    cache_path=r"C:\Users\soiku\Desktop\nse_history_cache.sqlite3"
)
```

To deliberately bypass the cache and download fresh data:

```python
download_market_historical(
    items=items,
    start="01-01-2016",
    end="29-06-2026",
    use_cache=False
)
```


## NSE stock and index premarket snapshot (separate DataFrame)

Historical downloads default to the previous completed day. To get the latest
pre-open snapshot separately, use `download_premarket()`. This does not change
historical OHLC candles, indicator calculations, or their SQLite cache tables.

```python
import asyncio
from nselocaldb import download_premarket

premarket_df = asyncio.run(
    download_premarket(
        stocks=True,
        indices=True,
        verbose=True
    )
)

print(premarket_df)
```

The returned DataFrame contains both stock and index rows, identified by
`record_type` (`STOCK` or `INDEX`). Useful columns include:

- `value_type`: `PREOPEN_IEP` for stocks and `INDEX_CURRENT_VALUE` for indices.
- `indicative_price`: stock IEP when NSE supplies it; for indices, the current
  index value from NSE's allIndices feed (not a stock IEP).
- `previous_close`, `change`, `percent_change`
- Stock quantities: `total_buy_quantity`, `total_sell_quantity`,
  `total_traded_quantity`
- `market_data_time`: source timestamp supplied by NSE for a stock row.
- `retrieved_at`: when your Python program received the response.
- `snapshot_status`: `PREOPEN_CURRENT`, `STALE_SOURCE_SNAPSHOT`,
  `OUTSIDE_PREOPEN_WINDOW`, or `SOURCE_TIME_UNAVAILABLE`.

A late-evening request can still return NSE's morning pre-open response.
Therefore, never treat `retrieved_at` alone as the market-data timestamp.
Use only rows marked `PREOPEN_CURRENT` as current pre-open stock data.

To fetch selected symbols only:

```python
premarket_df = asyncio.run(
    download_premarket(
        stock_symbols=["RELIANCE", "TCS", "HDFCBANK"],
        index_names=["NIFTY 50", "NIFTY BANK"]
    )
)
```

Each call appends its result to the dedicated `premarket_snapshots` table in
the same SQLite file (default: `nse_history_cache.sqlite3`). It does not read,
overwrite, or invalidate the historical `candles` or `coverage` tables.
Repeated calls are retained as separate timestamped snapshots.

**Timing:** NSE equity pre-open is 09:00–09:15 IST. Stock IEP values are
indicative until the auction is finalized. The index feed's current value is
not a guaranteed opening price; outside the pre-open window it may reflect
live market values. Run this function during the pre-open session when you
specifically need premarket information.

### Important: premarket is not daily OHLCV

The pre-open endpoint does **not** provide the final daily candle's
`open`, `high`, `low`, `close`, and `volume`. The IEP and pre-open
auction quantities are separate fields and must not be copied into historical
OHLCV columns.

To compare a downloaded historical DataFrame with another NSE DataFrame,
use the normalized stock `symbol` plus the trading `date` as the key.
Keep the equity `series` (for example, `EQ`) when reconciling stock rows.
Normalize dates to the same format/timezone first, and compare numeric OHLCV
values with a small floating-point tolerance. Do not join on row number or
symbol alone.

Today's completed daily OHLCV is only available after the session has
finished and NSE publishes the completed historical candle. During market
hours, a separate live quote/current-day OHLCV feed is needed; it should be
stored in its own DataFrame and reconciled against the historical candle
after market close. This premarket function intentionally does not pretend
to supply that live OHLCV.


## Current-day quote OHLCV + pre-open values (separate DataFrame)

Use `download_live_ohlcv()` when you need today's NSE quote snapshot together
with the separate pre-open auction values. Pass the stock symbols you want to
request; this avoids sending thousands of quote requests by default.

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
end-of-day close. Additional columns contain `record_type`, status/timestamps,
and separate `preopen_*` fields. Raw JSON payloads are not included in the
returned DataFrame. Index rows use `series="INDEX"`; index `volume` and other
stock-only fields remain blank.

The function first tries NSE's bulk NIFTY 500 equity feed for requested stocks,
then tries individual quote requests only for symbols missing from the bulk
response. NSE may still reject quote requests with HTTP 403; rejected symbols
are reported in the verbose output and are not fabricated.

- `market_phase`: `PREOPEN`, `LIVE`, or `CLOSED`.
- `data_status` identifies the quote snapshot type.
- `market_data_time` is the source timestamp when NSE supplies one;
  `retrieved_at` is the local fetch time.
- `preopen_status` indicates whether the pre-open source timestamp is current
  or stale. NSE may continue returning the morning pre-open snapshot later.
- At pre-open, quote OHLCV fields may be blank or not yet represent a regular
  session candle. Do not copy IEP into `open`.
- During market hours, quote OHLCV fields are a current-day snapshot, not a
  finalized daily candle. After close, use `download_market_historical()`
  as the final historical source and compare on `symbol`, `series`, and
  `date`.

Snapshots are appended to the separate SQLite table
`live_ohlcv_snapshots`. Historical `candles` and `coverage` tables are
not read, modified, or invalidated by this function.
