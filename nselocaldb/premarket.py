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


def _parse_nse_time(value):
    """Parse NSE timestamps such as '02-Dec-2026 09:09:55' into IST."""
    if not value:
        return None
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M"):
        try:
            return datetime.strptime(str(value).strip(), fmt).replace(tzinfo=IST)
        except ValueError:
            pass
    return None


def _snapshot_status(now, market_data_time):
    """Never label an old NSE response as a live/current pre-open snapshot."""
    in_preopen = now.hour == 9 and 0 <= now.minute <= 15
    if market_data_time is None:
        return "SOURCE_TIME_UNAVAILABLE" if in_preopen else "OUTSIDE_PREOPEN_WINDOW"
    age_seconds = (now - market_data_time).total_seconds()
    if (
        in_preopen
        and market_data_time.date() == now.date()
        and 0 <= age_seconds <= 15 * 60
        and market_data_time.hour == 9
        and market_data_time.minute <= 15
    ):
        return "PREOPEN_CURRENT"
    if age_seconds > 15 * 60 or market_data_time.date() != now.date():
        return "STALE_SOURCE_SNAPSHOT"
    return "OUTSIDE_PREOPEN_WINDOW"


def _stock_row(item, retrieved_at, snapshot_date, now):
    metadata = item.get("metadata") or {}
    detail = item.get("detail") or {}
    preopen = detail.get("preOpenMarket") or {}

    symbol = _first(metadata, "symbol")
    if not symbol:
        return None

    source_time_text = _first(preopen, "lastUpdateTime", "last_updated_time")
    source_time = _parse_nse_time(source_time_text)
    return {
        "record_type": "STOCK",
        "value_type": "PREOPEN_IEP",
        "symbol": str(symbol).strip(),
        "date": snapshot_date,
        "retrieved_at": retrieved_at,
        "market_data_time": source_time.strftime("%Y-%m-%d %H:%M:%S") if source_time else source_time_text,
        "snapshot_status": _snapshot_status(now, source_time),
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


def _index_row(item, retrieved_at, snapshot_date, now):
    name = _first(item, "index", "indexSymbol", "indexName")
    if not name:
        return None

    # allIndices supplies the current index value, not a timestamped pre-open IEP.
    return {
        "record_type": "INDEX",
        "value_type": "INDEX_CURRENT_VALUE",
        "symbol": str(name).strip(),
        "date": snapshot_date,
        "retrieved_at": retrieved_at,
        "market_data_time": None,
        "snapshot_status": _snapshot_status(now, None),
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
                payload TEXT,
                value_type TEXT,
                market_data_time TEXT,
                snapshot_status TEXT
            )
        """)
        # Upgrade databases created by earlier package versions safely.
        existing = {
            row[1] for row in connection.execute(
                "PRAGMA table_info(premarket_snapshots)"
            ).fetchall()
        }
        for column in ("value_type", "market_data_time", "snapshot_status"):
            if column not in existing:
                connection.execute(
                    f"ALTER TABLE premarket_snapshots ADD COLUMN {column} TEXT"
                )

        connection.executemany("""
            INSERT INTO premarket_snapshots (
                record_type, symbol, snapshot_date, retrieved_at,
                indicative_price, final_price, previous_close, change_value,
                percent_change, total_buy_quantity, total_sell_quantity,
                total_traded_quantity, open_value, high_value, low_value, payload,
                value_type, market_data_time, snapshot_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            (
                row["record_type"], row["symbol"], row["date"], row["retrieved_at"],
                row["indicative_price"], row["final_price"], row["previous_close"],
                row["change"], row["percent_change"], row["total_buy_quantity"],
                row["total_sell_quantity"], row["total_traded_quantity"],
                row["open"], row["high"], row["low"], row["payload"],
                row["value_type"], row["market_data_time"], row["snapshot_status"]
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
    """Fetch NSE pre-open stock data and current index values separately.

    market_data_time is the timestamp supplied by NSE for each stock row.
    retrieved_at is when this Python process received the response.
    snapshot_status warns when the response is stale or outside pre-open time.
    This function does not create daily OHLCV candles.
    """
    if not stocks and not indices:
        return pd.DataFrame()

    now = datetime.now(IST)
    retrieved_at = now.strftime("%Y-%m-%d %H:%M:%S")
    snapshot_date = now.strftime("%Y-%m-%d")
    rows = []
    timeout = aiohttp.ClientTimeout(total=45)

    async with aiohttp.ClientSession(headers=HEADERS, timeout=timeout) as session:
        # The NSE homepage sometimes returns 503 while individual API
        # routes are still available. Treat homepage warm-up as best-effort.
        try:
            async with session.get("https://www.nseindia.com") as response:
                if response.status >= 400 and verbose:
                    print(f"NSE homepage warm-up returned HTTP {response.status}; trying premarket APIs anyway.")
        except Exception as exc:
            if verbose:
                print(f"NSE homepage warm-up failed ({exc}); trying premarket APIs anyway.")
        await asyncio.sleep(0.25)

        if stocks:
            try:
                async with session.get(NSE_PREOPEN_URL, params={"key": "ALL"}) as response:
                    response.raise_for_status()
                    stock_payload = await response.json(content_type=None)
                stock_filter = (
                    {str(x).strip().upper() for x in stock_symbols}
                    if stock_symbols is not None else None
                )
                for item in stock_payload.get("data", []) if isinstance(stock_payload, dict) else []:
                    if not isinstance(item, dict):
                        continue
                    row = _stock_row(item, retrieved_at, snapshot_date, now)
                    if row and (stock_filter is None or row["symbol"].upper() in stock_filter):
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
                index_records = index_payload.get("data", []) if isinstance(index_payload, dict) else []
                for item in index_records:
                    if not isinstance(item, dict):
                        continue
                    row = _index_row(item, retrieved_at, snapshot_date, now)
                    if row and (index_filter is None or row["symbol"].upper() in index_filter):
                        rows.append(row)
            except Exception as exc:
                if verbose:
                    print(f"Index fetch failed: {exc}")

    columns = [
        "record_type", "value_type", "symbol", "date", "retrieved_at",
        "market_data_time", "snapshot_status", "indicative_price", "final_price",
        "previous_close", "change", "percent_change", "total_buy_quantity",
        "total_sell_quantity", "total_traded_quantity", "open", "high", "low",
        "payload"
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
        if not result.empty:
            print("Snapshot status counts:")
            print(result["snapshot_status"].value_counts(dropna=False).to_string())
        if not rows:
            print("NSE returned no rows. Run during the 09:00-09:15 IST pre-open session.")

    return result
