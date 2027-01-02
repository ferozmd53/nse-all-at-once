"""Event-driven Shoonya market-data and order-update WebSocket wrapper."""
from __future__ import annotations

import threading
import time

class ShoonyaWebSocket:
    def __init__(self, session, on_tick=None, on_order=None, on_status=None):
        self.session = session
        self.on_tick = on_tick or (lambda tick: None)
        self.on_order = on_order or (lambda order: None)
        self.on_status = on_status or (lambda status, detail=None: None)
        self.connected = threading.Event()
        self._started = False

    def _tick(self, tick):
        self.on_tick(tick)

    def _order(self, order):
        self.on_order(order)

    def _open(self):
        self.connected.set()
        self.on_status("CONNECTED", None)

    def _close(self):
        self.connected.clear()
        self.on_status("DISCONNECTED", None)

    def _error(self, error):
        self.on_status("ERROR", str(error))

    def start(self, wait_seconds=15):
        if self._started:
            return self
        self.session.api.start_websocket(
            subscribe_callback=self._tick,
            order_update_callback=self._order,
            socket_open_callback=self._open,
            socket_close_callback=self._close,
            socket_error_callback=self._error,
        )
        self._started = True
        if not self.connected.wait(wait_seconds):
            raise TimeoutError("Shoonya WebSocket did not confirm connection.")
        return self

    def subscribe(self, tokens, batch_size=10, delay=0.1):
        if not self.connected.is_set():
            raise RuntimeError("Connect the Shoonya WebSocket before subscribing.")
        tokens = list(dict.fromkeys(str(token).strip() for token in tokens if str(token).strip()))
        for start in range(0, len(tokens), batch_size):
            self.session.api.subscribe(tokens[start:start + batch_size])
            if delay:
                time.sleep(delay)
        return len(tokens)

    def close(self):
        self.connected.clear()
        close = getattr(self.session.api, "close_websocket", None)
        if callable(close):
            close()
        self._started = False
