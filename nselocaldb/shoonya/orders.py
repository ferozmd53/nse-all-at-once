"""Explicit Shoonya order placement helpers.

No order is sent unless the caller passes confirm=True. Market orders are
sent as MKT at zero price; there is no silent LIMIT fallback.
"""
def place_market_order(
    session,
    side,
    exchange,
    tradingsymbol,
    quantity,
    confirm=False,
    product_type="C",
    remarks="nselocaldb",
):
    if confirm is not True:
        raise PermissionError(
            "Order not sent. Pass confirm=True only after checking the order details."
        )
    side = str(side).strip().upper()
    if side not in ("B", "S", "BUY", "SELL"):
        raise ValueError("side must be BUY/B or SELL/S")
    side = "B" if side in ("B", "BUY") else "S"
    quantity = int(quantity)
    if quantity <= 0:
        raise ValueError("quantity must be a positive integer")
    if not str(exchange).strip() or not str(tradingsymbol).strip():
        raise ValueError("exchange and tradingsymbol are required")
    if product_type != "C":
        raise ValueError("This integration currently supports NORMAL product only (prd='C').")

    result = session.api.place_order(
        buy_or_sell=side,
        product_type="C",
        exchange=str(exchange).strip().upper(),
        tradingsymbol=str(tradingsymbol).strip(),
        quantity=quantity,
        discloseqty=0,
        price_type="MKT",
        price=0.0,
        retention="DAY",
        remarks=str(remarks)[:20],
    )
    if not isinstance(result, dict):
        raise RuntimeError(f"Shoonya returned an unexpected order response: {result!r}")
    return result
