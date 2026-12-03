# NSE All At Once

A Python package to download NSE historical daily and intraday OHLCV data, cache candles locally in SQLite, and calculate daily technical indicators.

## Quick Command Guide

Run in Command Prompt:

**1. Uninstall the existing version**

```bat
pip uninstall nselocaldb -y
pip install --upgrade --no-cache-dir git+https://github.com/ferozmd53/nse-all-at-once.git
```

## Download stock and index history

Use one function for stocks, indices, or a mixed list. Stock daily OHLCV history is fetched from the NSE Charting API in one full-range request per symbol; index history continues to use the NSE index-history endpoint. The existing function interface, output columns, SQLite cache, and indicator calculations are preserved.

```python
import asyncio
import pandas as pd
from nselocaldb import download_market_historical
from nselocaldb import symbols
from nselocaldb import add_daily_indicators
from nselocaldb import download_intraday_historical

STOCK = symbols.fo()["symbol"].tolist()[:5]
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
    final_df = add_daily_indicators(pd.concat(data, ignore_index=True))
    print(final_df.tail(5))
else:
    print("No historical data returned.")
df = download_intraday_historical(
    items=items,
    start="01-12-2026",
    intervals=["1m", "5m", "15m", "1h"],
    verbose=True
)

print(df.to_string(index=False))
```
 OHLC can be aggregated safely. NSE charting endpoints and access rules may change; request failures are printed when `verbose=True`.


## Live OHLCV and indicators (SQLite)

The live updater polls the NSE charting 1-minute candle endpoint and stores
all timeframes in the same SQLite file. It builds 5m, 15m, 1h and daily candles
locally from the 1m feed. Existing daily and intraday history in that database
is copied into the live tables for indicator warm-up.

```python
from nselocaldb import run_live, get_live_data, get_live_indicators

items = ["INDHOTEL", "RELIANCE"]

try:
    run_live(
        items=items,
        poll_seconds=5,
        history_days=5,
        cache_path="nse_history_cache.sqlite3",
        verbose=True,
    )
except KeyboardInterrupt:
    print("Live updater stopped.")

# Read the latest stored candles and indicators (no network request).
print(get_live_data(items, intervals=["1m", "5m", "15m", "1h", "1d"], limit=5))
print(get_live_indicators(items, intervals=["1m", "5m", "15m", "1h", "1d"]))
```

Live tables are `live_candles` and `live_indicators`. SQLite WAL mode and
indexed symbol/timeframe lookups are enabled. The updater uses polling, so
refresh speed depends on the NSE response and the configured polling interval;
SQLite makes local reads fast but cannot remove network latency.

## Download all NSE timeframes in one call

Use the same NSE Charting API downloader for intraday, daily and weekly candles.
All selected intervals are returned in one DataFrame and use the SQLite candle cache.
NWE bands/signals and Constant Mirror indicators are calculated independently
for each symbol and timeframe by default; the indicator formulas and defaults
are the same as the existing daily indicator function.

Supported intervals: `1m`, `5m`, `15m`, `1h`, `1d`, `1w`.

```python
from nselocaldb import download_all_timeframes

df = download_all_timeframes(
    items=["ACC", "HCLTECH", "PNB"],
    start="01-01-1990",
    end="03-12-2026",
    intervals=["1m", "5m", "15m", "1h", "1d", "1w"],
    cache_path="nse_history_cache.sqlite3",
    verbose=True,
)

print(df.to_string(index=False))
```

Output includes the OHLCV columns plus `NADA_UPR`, `NADA_LWRr`,
`NADA_buy`, `NADA_sell`, `mirror`, `mirror_sell`, `cls_above` and
`cls_belo`. Intraday dates include IST time; daily and weekly dates contain
only the trading date. Use `include_indicators=False` to return raw OHLCV only.
