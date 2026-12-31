"""Shoonya WebSocket live tick and order-update handling."""
import threading

class ShoonyaWebSocket:
    def __init__(self, api, on_tick=None, on_order=None, on_open=None, on_error=None, on_close=None):
        self.api, self.on_tick, self.on_order = api, on_tick, on_order
        self.on_open, self.on_error, self.on_close = on_open, on_error, on_close
        self.connected, self.ticks = False, {}
        self._lock = threading.RLock()

    def _tick(self, data):
        if not isinstance(data, dict) or not data.get("tk"): return
        token = str(data["tk"])
        tick = {"exchange": data.get("e"), "token": token, "ltp": data.get("lp"),
                "open": data.get("o"), "high": data.get("h"), "low": data.get("l"),
                "close": data.get("c"), "volume": data.get("v"), "raw": dict(data)}
        with self._lock: self.ticks[token] = tick
        if self.on_tick: self.on_tick(dict(tick))

    def _open(self):
        self.connected = True
        if self.on_open: self.on_open()

    def _order(self, data):
        if self.on_order: self.on_order(data)

    def _error(self, error):
        if self.on_error: self.on_error(error)

    def _close(self):
        self.connected = False
        if self.on_close: self.on_close()

    def start(self):
        self.api.start_websocket(subscribe_callback=self._tick, order_update_callback=self._order,
            socket_open_callback=self._open, socket_close_callback=self._close,
            socket_error_callback=self._error)

    def subscribe(self, exchange_tokens):
        values = list(dict.fromkeys(str(x).strip() for x in exchange_tokens if str(x).strip()))
        if values: self.api.subscribe(values)

    def unsubscribe(self, exchange_tokens):
        values = list(dict.fromkeys(str(x).strip() for x in exchange_tokens if str(x).strip()))
        if values: self.api.unsubscribe(values)

    def snapshot(self):
        with self._lock: return {k: dict(v) for k, v in self.ticks.items()}
