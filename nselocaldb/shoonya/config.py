"""Configuration helpers for the optional Shoonya integration."""
from pathlib import Path
import os

def excel_path():
    configured = os.environ.get("SHOONYA_EXCEL_PATH")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / "Desktop" / "VII_CLASS.xlsm"

def login_sheet():
    return os.environ.get("SHOONYA_LOGIN_SHEET", "LOGIN")

def symbols_sheet():
    return os.environ.get("SHOONYA_SYMBOLS_SHEET", "symbols")

def jkey_cell():
    return os.environ.get("SHOONYA_JKEY_CELL", "B20")

def receiver_host():
    return os.environ.get("SHOONYA_JKEY_HOST", "127.0.0.1")

def receiver_port():
    return int(os.environ.get("SHOONYA_JKEY_PORT", "8765"))

WEB_HOST = "https://trade.shoonya.com/NorenWClientWeb/"
WEB_SOCKET = "wss://trade.shoonya.com/NorenWSWeb/"
