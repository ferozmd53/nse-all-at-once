# nse-all-at-once

NSE historical, intraday and live market data with SQLite caching and indicators.

## Shoonya integration

Shoonya interfaces are available under `nselocaldb.shoonya`:

- `ShoonyaSession`: authenticate with user ID, password and a captured jKey.
- `ShoonyaWebSocket`: receive live LTP, day OHLC, volume and order updates.
- `ExcelWings`: read symbols and update six live-data cells starting at column B; other columns are left untouched.
- `ShoonyaOrders`: place MKT orders, cancel orders and read order status.
- `InstrumentMaster`: cache exchange instrument masters and resolve symbol tokens.

### Market orders

`ShoonyaOrders.place_market_order(..., confirm=True)` sends `price_type="MKT"` and price 0.0. It does not convert an MKT order to LIMIT. The explicit confirmation argument is required before a real broker order is sent. Shoonya can still reject MKT orders for API sessions or account/product restrictions; check the returned broker response. No claim is made that the broker accepts MKT orders for every account.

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
