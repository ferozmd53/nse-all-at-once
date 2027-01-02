# NSE All At Once

A Python package to download NSE historical daily and intraday OHLCV data, cache candles locally in SQLite, and calculate daily technical indicators.

## Quick Command Guide

Run in Command Prompt:

**1. Uninstall the existing version**

```bat
#Restored commit: 29fb5543f4dcff0166e885218f85f6676787c02b
pip uninstall nselocaldb -y
pip install --upgrade --no-cache-dir git+https://github.com/ferozmd53/nse-all-at-once.git
```

## Download stock and index history and live indicators


```python
import time
from datetime import datetime
from nselocaldb import symbols
from nselocaldb import download_all_timeframes

STOCK = symbols.fo()["symbol"].tolist()[1:3]
INDEX = symbols.indices()["symbol"].tolist()[0:10]

print("STOCK COUNT:", len(STOCK))
print("INDEX COUNT:", len(INDEX))

items = STOCK + INDEX
intervals=["1d"]#["1m", "5m", "15m", "1h", "1d", "1w"]
df = download_all_timeframes(
    items=items,
    start="01-01-1990",
    end="03-12-2026",
    intervals=intervals,
    cache_path="nse_history_cache.sqlite3",
    verbose=True
)

if df is not None and not df.empty:
#    print("\nLATEST INDICATORS FOR EACH SYMBOL AND TIMEFRAME:")

#    print(df.groupby(["symbol", "interval"]).tail(1).to_string(index=False))
    latest = df.groupby(["symbol", "interval"]).tail(1)
    signals = latest[(latest["NADA_buy"].eq("BUY") & latest["NAD_below"].eq("below"))| (latest["NADA_sell"].eq("SELL") & latest["NAD_above"].eq("above"))]
    print("\nSIGNALS ONLY:")
    print(signals.to_string(index=False) if not signals.empty else "No signals now.")
else:
    print("No historical data returned.")

## Optional Shoonya Finvasia integration

The Shoonya connector is isolated under `nselocaldb/shoonya/`. It does not
replace or modify the NSE historical downloader, SQLite candle cache, or
indicator calculations.

### Install the optional Windows dependencies

```bat
pip install --upgrade --no-cache-dir "git+https://github.com/ferozmd53/nse-all-at-once.git#egg=nselocaldb[shoonya]"
```

Keep your existing `VII_CLASS.xlsm` workbook open in Excel. By default the
connector reads `LOGIN!B3` (user ID), `LOGIN!B4` (password), and the saved
browser jKey from `LOGIN!B20`. The workbook path can be changed with
`SHOONYA_EXCEL_PATH`; the jKey cell can be changed with
`SHOONYA_JKEY_CELL`.

### Reuse the captured browser jKey

```python
from nselocaldb import connect_shoonya

session = connect_shoonya()
```

A saved jKey is checked first with a read-only Order Book request. If it is
valid, Chrome is not touched. If it is missing or expired, the connector starts
a local receiver on `127.0.0.1:8765` and asks the already-installed Shoonya
Chrome extension to scan/reload the existing Shoonya tab and deliver the new
jKey to Excel. The key is never printed. The extension must already be enabled
and configured to post to the local receiver.

`AUTH_CODE` is a separate OAuth/browser-authentication value; it is not
interchangeable with the captured web jKey. If Shoonya requires a fresh
interactive login, complete it in the existing Shoonya browser session first,
then run `connect_shoonya()` again.

### Live WebSocket and instrument tokens

```python
from nselocaldb import connect_shoonya, ShoonyaWebSocket, resolve_shoonya_instrument

session = connect_shoonya()
instrument = resolve_shoonya_instrument(session, "RELIANCE")
feed = ShoonyaWebSocket(session, on_tick=print, on_order=print)
feed.start()
feed.subscribe([f"NSE|{instrument['token']}"])
```

The WebSocket callbacks are event-driven. Subscriptions are sent in batches of
10 tokens by default. Resolve each symbol with `resolve_shoonya_instrument`
before subscribing.

### Excel live quote output

```python
from nselocaldb.shoonya.excel import ShoonyaExcel

excel = ShoonyaExcel()
symbols = excel.open()  # reads symbols!A2:A...
# Call excel.update_ticks(latest_by_symbol) from your tick aggregation loop.
```

The example writes the live quote block to columns B:G on the `symbols` sheet.
Change `output_start_cell` or the class settings if those columns are already
used in your workbook.

### Market orders (NORMAL product, MKT order type)

```python
from nselocaldb import place_shoonya_market_order

# Explicit confirmation is mandatory; this sends a live broker order.
result = place_shoonya_market_order(
    session,
    side="BUY",
    exchange="NSE",
    tradingsymbol="RELIANCE-EQ",
    quantity=1,
    product_type="C",  # NORMAL
    confirm=True,
)
print(result)
```

The request uses Shoonya product `prd="C"` (NORMAL), order type
`prctyp="MKT"`, and price `prc="0"`. There is no automatic LIMIT fallback.
Shoonya may reject an API market order; the connector returns the broker
response and does not change the order type. Never set `confirm=True` until
you have independently checked the symbol, side, and quantity.

The integration does not submit orders during import, login, WebSocket startup,
or symbol resolution. No live order has been tested as part of this code change.
