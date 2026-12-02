"""NSE pre-open market snapshots for equities and indices.

Premarket snapshots are stored separately from historical candles. They are
never written to the historical candles/coverage tables.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import aiohttp
import pandas as pd

from .historical import HEADERS

NSE_PREOPEN_URL = "https://www.nseindia.com/api/market-data-pre-open"
NSE_INDICES_URL = "https://www.nseindia.com/api/allIndices"
IST = ZoneInfo("Asia/Kolkata")


def _number(value):
    """Convert NSE numeric strings to numbers without turning blanks into zero."""
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _first(mapping, *keys):
    if not isinstance(mapping, dict):
        return None
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return None


def _stock_row(item, retrieved_at, snapshot_date):
    metadata = item.get("metadata") or {}
    detail = item.get("detail") or {}
    preopen = detail.get("preOpenMarket") or {}

    symbol = _first(metadata, "symbol")
    if not symbol:
        return None

    return {
        "record_type": "STOCK",
        "symbol": str(symbol).strip(),
        "date": snapshot_date,
        "retrieved_at": retrieved_at,
        "indicative_price": _number(_first(preopen, "IEP", "iep")),
        "final_price": _number(_first(preopen, "finalPrice", "final_price")),
        "previous_close": _number(_first(metadata, "previousClose", "prevClose")),
        "change": _number(_first(metadata, "change")),
        "percent_change": _number(_first(metadata, "pChange", "percentChange")),
        "total_buy_quantity": _number(_first(preopen, "totalBuyQuantity", "totalBuyQty")),
        "total_sell_quantity": _number(_first(preopen, "totalSellQuantity", "totalSellQty")),
        "total_traded_quantity": _number(_first(preopen, "totalTradedVolume", "totalTradedQuantity")),
        "open": None,
        "high": None,
        "low": None,
        "payload": json.dumps(item, ensure_ascii=False, default=str),
    }


def _index_row(item, retrieved_at, snapshot_date):
    name = _first(item, "index", "indexSymbol", "indexName")
    if not name:
        return None

    # NSE's allIndices feed supplies the index's current value. During the
    # pre-open session this is indicative; outside that session it may be live.
    return {
        "record_type": "INDEX",
        "symbol": str(name).strip(),
        "date": snapshot_date,
        "retrieved_at": retrieved_at,
        "indicative_price": _number(_first(item, "last", "indexValue")),
        "final_price": None,
        "previous_close": _number(_first(item, "previousClose", "prevClose")),
        "change": _number(_first(item, "variation", "change")),
        "percent_change": _number(_first(item, "percentChange", "pChange")),
        "total_buy_quantity": None,
        "total_sell_quantity": None,
        "total_traded_quantity": None,
        "open": _number(_first(item, "open")),
        "high": _number(_first(item, "high")),
        "low": _number(_first(item, "low")),
        "payload": json.dumps(item, ensure_ascii=False, default=str),
    }


def _save_snapshots(rows, cache_path):
    """Append snapshots to dedicated tables; never touch candle cache tables."""
    connection = sqlite3.connect(cache_path)
    try:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS premarket_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                record_type TEXT NOT NULL,
                symbol TEXT NOT NULL,
                snapshot_date TEXT NOT NULL,
                retrieved_at TEXT NOT NULL,
                indicative_price REAL,
                final_price REAL,
                previous_close REAL,
                change_value REAL,
                percent_change REAL,
                total_buy_quantity REAL,
                total_sell_quantity REAL,
                total_traded_quantity REAL,
                open_value REAL,
                high_value REAL,
                low_value REAL,
                payload TEXT
            )
        """)
        connection.executemany("""
            INSERT INTO premarket_snapshots (
                record_type, symbol, snapshot_date, retrieved_at,
                indicative_price, final_price, previous_close, change_value,
                percent_change, total_buy_quantity, total_sell_quantity,
                total_traded_quantity, open_value, high_value, low_value, payload
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            (
                row["record_type"], row["symbol"], row["date"], row["retrieved_at"],
                row["indicative_price"], row["final_price"], row["previous_close"],
                row["change"], row["percent_change"], row["total_buy_quantity"],
                row["total_sell_quantity"], row["total_traded_quantity"],
                row["open"], row["high"], row["low"], row["payload"]
            )
            for row in rows
        ])
        connection.commit()
    finally:
        connection.close()


async def download_premarket(
    *,
    stocks=True,
    indices=True,
    stock_symbols=None,
    index_names=None,
    cache_path="nse_history_cache.sqlite3",
    save=True,
    verbose=False,
):
    """Fetch the latest NSE pre-open snapshot as a separate DataFrame.

    Args:
        stocks: Fetch NSE equity pre-open data using key=ALL.
        indices: Fetch NSE index values from NSE's allIndices feed.
        stock_symbols: Optional iterable to restrict returned stock symbols.
        index_names: Optional iterable to restrict returned index names.
        cache_path: SQLite path. Snapshots use their own table and do not
            modify historical candle or coverage tables.
        save: Append the fetched snapshot to the dedicated SQLite table.
        verbose: Print basic fetch counts.

    Returns:
        One DataFrame containing STOCK and INDEX rows, separate from history.
        Each call records retrieved_at so repeated snapshots remain distinct.

    Note:
        Stock indicative price is populated only when NSE supplies IEP.
        Index current value is labelled indicative_price; it is not an
        opening-price guarantee. Values outside 09:00-09:15 IST may be live
        market values rather than pre-open auction values.
    """
    if not stocks and not indices:
        return pd.DataFrame()

    now = datetime.now(IST)
    retrieved_at = now.strftime("%Y-%m-%d %H:%M:%S")
    snapshot_date = now.strftime("%Y-%m-%d")
    rows = []
    timeout = aiohttp.ClientTimeout(total=45)

    async with aiohttp.ClientSession(headers=HEADERS, timeout=timeout) as session:
        # Establish NSE cookies once for both API requests.
        async with session.get("https://www.nseindia.com") as response:
            response.raise_for_status()

        await asyncio.sleep(0.25)

        if stocks:
            try:
                async with session.get(
                    NSE_PREOPEN_URL, params={"key": "ALL"}
                ) as response:
                    response.raise_for_status()
                    stock_payload = await response.json(content_type=None)

                stock_filter = (
                    {str(x).strip().upper() for x in stock_symbols}
                    if stock_symbols is not None else None
                )
                for item in stock_payload.get("data", []) if isinstance(stock_payload, dict) else []:
                    if not isinstance(item, dict):
                        continue
                    row = _stock_row(item, retrieved_at, snapshot_date)
                    if row and (
                        stock_filter is None or row["symbol"].upper() in stock_filter
                    ):
                        rows.append(row)
            except Exception as exc:
                if verbose:
                    print(f"Stock premarket fetch failed: {exc}")

        if indices:
            try:
                async with session.get(NSE_INDICES_URL) as response:
                    response.raise_for_status()
                    index_payload = await response.json(content_type=None)

                index_filter = (
                    {str(x).strip().upper() for x in index_names}
                    if index_names is not None else None
                )
                index_records = (
                    index_payload.get("data", [])
                    if isinstance(index_payload, dict) else []
                )
                for item in index_records:
                    if not isinstance(item, dict):
                        continue
                    row = _index_row(item, retrieved_at, snapshot_date)
                    if row and (
                        index_filter is None or row["symbol"].upper() in index_filter
                    ):
                        rows.append(row)
            except Exception as exc:
                if verbose:
                    print(f"Index premarket fetch failed: {exc}")

    columns = [
        "record_type", "symbol", "date", "retrieved_at",
        "indicative_price", "final_price", "previous_close", "change",
        "percent_change", "total_buy_quantity", "total_sell_quantity",
        "total_traded_quantity", "open", "high", "low", "payload"
    ]
    result = pd.DataFrame(rows, columns=columns)

    numeric_columns = [
        "indicative_price", "final_price", "previous_close", "change",
        "percent_change", "total_buy_quantity", "total_sell_quantity",
        "total_traded_quantity", "open", "high", "low"
    ]
    for column in numeric_columns:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    if save and rows:
        _save_snapshots(rows, cache_path)

    if verbose:
        print(
            f"Premarket snapshot: {len(result)} rows "
            f"({(result['record_type'] == 'STOCK').sum()} stocks, "
            f"{(result['record_type'] == 'INDEX').sum()} indices)"
        )
        print(f"Retrieved at: {retrieved_at} IST")
        if not rows:
            print("NSE returned no premarket rows. Check during the 09:00-09:15 IST session.")

    return result
