# NSE All At Once

A Python package to download NSE historical daily and intraday OHLCV data, cache candles locally in SQLite, and calculate daily technical indicators.

## Quick Command Guide

Run in Command Prompt:

**1. Uninstall the existing version**

```bat
#Restored commit: 1af4b499a1cd1a6a2c21f45e04d84776b17cab95
#Restored commit: 76dc00e79709ecf5c4c5f508700055c7767c7234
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

## Shoonya integration

Shoonya interfaces are available under `nselocaldb.shoonya`:

- `ShoonyaSession`: authenticate with user ID, password and a captured jKey.
- `ShoonyaWebSocket`: receive live LTP, day OHLC, volume and order updates.
- `ExcelWings`: read symbols and update six live-data cells starting at column B; other columns are left untouched.
- `ShoonyaOrders`: place MKT orders, cancel orders and read order status.
- `InstrumentMaster`: cache exchange instrument masters and resolve symbol tokens.

### Market orders

`ShoonyaOrders.place_market_order(..., confirm=True)` sends `price_type="MKT"` and price 0.0 using the jKey-authenticated Shoonya session. It does not convert an MKT order to LIMIT. The explicit confirmation argument is required before a real broker order is sent. Shoonya can still reject MKT orders for API sessions or account/product restrictions; check the returned broker response.

Never commit passwords, TOTP/API secrets or jKeys. Supply credentials at runtime and keep credential workbooks private.

Example (actual order call intentionally commented out):

```python
from nselocaldb.shoonya import ShoonyaSession, ShoonyaOrders
session = ShoonyaSession()
session.login_with_jkey(user_id, password, jkey)
orders = ShoonyaOrders(session.require_login())
# response = orders.place_market_order("B", "NSE", "RELIANCE-EQ", 1,
#                                       product_type="I", confirm=True)
```

Shoonya modules are separate from existing NSE history, SQLite cache and indicator calculations.
