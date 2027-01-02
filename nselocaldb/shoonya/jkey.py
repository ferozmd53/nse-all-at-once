"""Local receiver for the user's existing Chrome jKey-capture extension.

The extension posts captured keys to 127.0.0.1:8765/jkey. Keys are never
printed or written to logs. The default Excel destination is LOGIN!B20.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .config import excel_path, login_sheet, jkey_cell, receiver_host, receiver_port

class JKeyReceiver:
    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._captured = ""
        self._scan_requested = False
        self._reload_requested = False
        self._server = None
        self._thread = None

    @staticmethod
    def read_excel_jkey():
        path = excel_path()
        if not path.exists():
            return ""
        try:
            import xlwings as xw
            book = xw.Book(str(path))
            value = book.sheets[login_sheet()].range(jkey_cell()).value
            return str(value).strip() if value else ""
        except Exception as exc:
            raise RuntimeError(
                f"Cannot read {login_sheet()}!{jkey_cell()} from Excel. "
                "Install xlwings and keep the workbook accessible."
            ) from exc

    @staticmethod
    def save_excel_jkey(value):
        if not value or len(value.strip()) < 12:
            raise ValueError("Shoonya returned an empty or malformed jKey.")
        path = excel_path()
        if not path.exists():
            raise FileNotFoundError(f"Excel workbook not found: {path}")
        try:
            import xlwings as xw
            book = xw.Book(str(path))
            book.sheets[login_sheet()].range(jkey_cell()).value = value.strip()
            book.save()
        except Exception as exc:
            raise RuntimeError(
                f"Could not save captured jKey to {login_sheet()}!{jkey_cell()}."
            ) from exc

    def start(self):
        if self._server:
            return self
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, code, body=b"OK", content_type="text/plain"):
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if urlparse(self.path).path != "/scan":
                    self._send(404, b"Not found")
                    return
                with owner._lock:
                    result = {
                        "scan": owner._scan_requested,
                        "reload": owner._reload_requested,
                    }
                    owner._scan_requested = False
                    owner._reload_requested = False
                self._send(200, json.dumps(result).encode(), "application/json")

            def do_POST(self):
                route = urlparse(self.path).path
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > 65536:
                        self._send(400, b"Invalid payload")
                        return
                    raw = self.rfile.read(length)
                    data = json.loads(raw.decode("utf-8"))
                    if route == "/jkey":
                        if not isinstance(data, dict):
                            raise ValueError("Invalid jKey payload")
                        key = str(data.get("jkey", "")).strip()
                        host = str(data.get("request_host", "")).lower().strip()
                        if not (host == "shoonya.com" or host.endswith(".shoonya.com")):
                            self._send(400, b"Untrusted request host")
                            return
                        if len(key) < 12:
                            self._send(400, b"Invalid jKey")
                            return
                        owner.save_excel_jkey(key)
                        with owner._lock:
                            owner._captured = key
                            owner._event.set()
                        self._send(200)
                        return
                    if route in ("/heartbeat", "/tabs", "/candidate"):
                        self._send(200)
                        return
                    self._send(404, b"Not found")
                except Exception:
                    self._send(400, b"Bad request")

            def log_message(self, fmt, *args):
                return

        self._server = ThreadingHTTPServer((receiver_host(), receiver_port()), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def request_capture(self, reload_tab=True):
        with self._lock:
            self._captured = ""
            self._event.clear()
            self._scan_requested = True
            self._reload_requested = bool(reload_tab)

    def wait_for_key(self, timeout=20):
        if not self._event.wait(timeout):
            return ""
        with self._lock:
            return self._captured

    def close(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
