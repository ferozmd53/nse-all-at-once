"""Shoonya web-session authentication using the captured browser jKey."""
from __future__ import annotations

from dataclasses import dataclass
import time

from .config import excel_path, login_sheet, WEB_HOST, WEB_SOCKET
from .jkey import JKeyReceiver

@dataclass
class ShoonyaSession:
    api: object
    user_id: str
    account_id: str
    jkey: str

    def __repr__(self):
        return (
            f"ShoonyaSession(user_id={self.user_id!r}, "
            f"account_id={self.account_id!r}, jkey=<hidden>)"
        )

def _read_login_values():
    path = excel_path()
    if not path.exists():
        raise FileNotFoundError(f"Shoonya Excel workbook not found: {path}")
    try:
        import xlwings as xw
        book = xw.Book(str(path))
        sheet = book.sheets[login_sheet()]
        user_id = str(sheet.range("B3").value or "").strip()
        password = str(sheet.range("B4").value or "")
        auth_code = str(sheet.range("B7").value or "").strip()
        return user_id, password, auth_code
    except Exception as exc:
        raise RuntimeError(
            f"Could not read LOGIN!B3, B4 and B7 from {path}. "
            "Install xlwings and check the workbook."
        ) from exc

def _api_class():
    try:
        from NorenRestApiPy.NorenApi import NorenApi
    except ImportError as exc:
        raise ImportError(
            "Shoonya support requires NorenRestApiPy. "
            "Install the optional dependency with: pip install NorenRestApiPy"
        ) from exc
    return NorenApi

def _new_api(user_id, password, jkey):
    api = _api_class()(host=WEB_HOST, websocket=WEB_SOCKET)
    api.set_session(user_id, password, jkey)
    return api

def validate_jkey(user_id, password, jkey, api=None):
    """Read-only validation. UNKNOWN is deliberately not treated as INVALID."""
    if not jkey:
        return "INVALID", "No saved jKey"
    try:
        api = api or _new_api(user_id, password, jkey)
        last = None
        for attempt in range(3):
            last = api.get_order_book()
            if isinstance(last, list):
                return "VALID", "Shoonya Order Book accepted the session"
            if isinstance(last, dict):
                stat = str(last.get("stat", "")).upper()
                message = str(last.get("emsg") or last.get("message") or last)
                upper = message.upper()
                if stat in ("OK", "SUCCESS"):
                    return "VALID", message[:300]
                if any(x in upper for x in (
                    "INVALID SESSION", "SESSION EXPIRED", "INVALID SESSION KEY",
                    "SESSION NOT FOUND", "INVALID TOKEN", "TOKEN EXPIRED"
                )):
                    return "INVALID", message[:300]
                return "UNKNOWN", message[:300]
            if last is not None:
                return "UNKNOWN", f"Unexpected response type: {type(last).__name__}"
            if attempt < 2:
                time.sleep(1)
        return "UNKNOWN", "Order Book returned no response after three attempts"
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        upper = message.upper()
        if any(x in upper for x in (
            "INVALID SESSION", "SESSION EXPIRED", "INVALID SESSION KEY",
            "SESSION NOT FOUND", "INVALID TOKEN", "TOKEN EXPIRED"
        )):
            return "INVALID", message[:300]
        return "UNKNOWN", message[:300]

def connect(capture_timeout=25, receiver=None):
    """Reuse LOGIN!B20; recapture from the existing Shoonya Chrome tab if needed.

    LOGIN!B7 (AUTH_CODE) is read as part of the workbook credentials but is
    not substituted for the browser jKey. A fresh web login, if required,
    must be completed in the existing Shoonya browser session before capture.
    """
    user_id, password, _auth_code = _read_login_values()
    if not user_id or not password:
        raise ValueError("LOGIN!B3 (user ID) and B4 (password) must be filled.")

    receiver = receiver or JKeyReceiver()
    try:
        receiver.start()
        saved = receiver.read_excel_jkey()
        if saved:
            status, detail = validate_jkey(user_id, password, saved)
            if status == "VALID":
                return ShoonyaSession(
                    api=_new_api(user_id, password, saved),
                    user_id=user_id,
                    account_id=user_id,
                    jkey=saved,
                )
            if status == "UNKNOWN":
                raise RuntimeError(
                    "Saved jKey validation was inconclusive; it was not discarded. "
                    f"Shoonya response: {detail}"
                )

        print("Saved jKey is missing or expired. Requesting capture from the existing Shoonya Chrome tab...")
        receiver.request_capture(reload_tab=True)
        captured = receiver.wait_for_key(timeout=capture_timeout)
        if not captured:
            raise TimeoutError(
                "No jKey was captured. Confirm Chrome has the existing Shoonya "
                "extension enabled and that you are logged in to trade.shoonya.com."
            )
        status, detail = validate_jkey(user_id, password, captured)
        if status != "VALID":
            raise RuntimeError(f"Captured jKey was not confirmed valid ({status}): {detail}")
        return ShoonyaSession(
            api=_new_api(user_id, password, captured),
            user_id=user_id,
            account_id=user_id,
            jkey=captured,
        )
    finally:
        if receiver is not None:
            receiver.close()
