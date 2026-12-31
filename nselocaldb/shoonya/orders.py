"""Explicit Shoonya MKT order, cancellation and order-status operations."""
class ShoonyaOrders:
    def __init__(self, api): self.api = api

    def place_market_order(self, side, exchange, trading_symbol, quantity,
                           product_type="I", confirm=False, remarks=None):
        if confirm is not True:
            raise RuntimeError("Live order blocked. Pass confirm=True after checking order details.")
        side = str(side).upper()
        if side not in ("B", "S"): raise ValueError("side must be B or S")
        quantity = int(quantity)
        if quantity <= 0: raise ValueError("quantity must be positive")
        if not exchange or not trading_symbol: raise ValueError("exchange and trading_symbol required")
        return self.api.place_order(buy_or_sell=side, product_type=str(product_type).upper(),
            exchange=str(exchange).upper(), tradingsymbol=str(trading_symbol).upper(),
            quantity=quantity, discloseqty=0, price_type="MKT", price=0.0,
            trigger_price=0, retention="DAY", remarks=remarks)

    def cancel_order(self, order_number):
        return self.api.cancel_order(str(order_number).strip())

    def order_book(self): return self.api.get_order_book()

    def single_order_history(self, order_number):
        return self.api.single_order_history(str(order_number).strip())
