"""Separate NSE pre-open + current-day quote snapshots.

This module deliberately does not write to historical candles/coverage.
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
from .premarket import (
    NSE_PREOPEN_URL, NSE_INDICES_URL, _number, _first, _parse_nse_time,
    _snapshot_status,
)

IST = ZoneInfo("Asia/Kolkata")
NSE_HOME = "https://www.nseindia.com"
NSE_QUOTE_URL = "https://www.nseindia.com/api/quote-equity"


def _market_phase(now):
    minute = now.hour * 60 + now.minute
    if 9 * 60 <= minute < 9 * 60 + 15:
        return "PREOPEN"
    if 9 * 60 + 15 <= minute < 15 * 60 + 30:
        return "LIVE"
    return "CLOSED"


def _preopen_map(payload):
    result = {}
    records = payload.get("data", []) if isinstance(payload, dict) else []
    for item in records:
        if not isinstance(item, dict):
            continue
        metadata = item.get("metadata") or {}
        detail = item.get("detail") or {}
        pre = detail.get("preOpenMarket") or {}
        symbol = _first(metadata, "symbol")
        if not symbol:
            continue
        result[str(symbol).strip().upper()] = {
            "preopen_iep": _number(_first(pre, "IEP", "iep")),
            "preopen_final_price": _number(_first(pre, "finalPrice", "final_price")),
            "preopen_previous_close": _number(_first(metadata, "previousClose", "prevClose")),
            "preopen_buy_quantity": _number(_first(pre, "totalBuyQuantity", "totalBuyQty")),
            "preopen_sell_quantity": _number(_first(pre, "totalSellQuantity", "totalSellQty")),
            "preopen_traded_quantity": _number(_first(pre, "totalTradedVolume", "totalTradedQuantity")),
            "preopen_market_data_time": _parse_nse_time(_first(pre, "lastUpdateTime", "last_updated_time")),
        }
    return result


def _quote_row(symbol, quote, preopen, now, retrieved_at):
    metadata = quote.get("metadata") or {}
    price = quote.get("priceInfo") or {}
    day = price.get("intraDayHighLow") or {}
    trade = (quote.get("marketDeptOrderBook") or {}).get("tradeInfo") or {}
    source_time = _parse_nse_time(_first(metadata, "lastUpdateTime", "lastUpdate"))
    phase = _market_phase(now)

    row = {
        "record_type": "STOCK",
        "symbol": symbol,
        "series": _first(metadata, "series"),
        "date": now.strftime("%Y-%m-%d"),
        "retrieved_at": retrieved_at,
        "market_data_time": source_time.strftime("%Y-%m-%d %H:%M:%S") if source_time else None,
        "market_phase": phase,
        "data_status": "LIVE_QUOTE" if phase == "LIVE" else ("PREOPEN_ONLY" if phase == "PREOPEN" else "POST_SESSION_QUOTE"),
        "open": _number(_first(price, "open")),
        "high": _number(_first(day, "max", "high")),
        "low": _number(_first(day, "min", "low")),
        "last_price": _number(_first(price, "lastPrice")),
        "previous_close": _number(_first(price, "previousClose")),
        "volume": _number(_first(trade, "totalTradedVolume", "totalTradedQuantity")),
        "preopen_iep": preopen.get("preopen_iep"),
        "preopen_final_price": preopen.get("preopen_final_price"),
        "preopen_previous_close": preopen.get("preopen_previous_close"),
        "preopen_buy_quantity": preopen.get("preopen_buy_quantity"),
        "preopen_sell_quantity": preopen.get("preopen_sell_quantity"),
        "preopen_traded_quantity": preopen.get("preopen_traded_quantity"),
        "preopen_market_data_time": (
            preopen["preopen_market_data_time"].strftime("%Y-%m-%d %H:%M:%S")
            if preopen.get("preopen_market_data_time") else None
        ),
        "preopen_status": _snapshot_status(now, preopen.get("preopen_market_data_time")),
        "payload": json.dumps(quote, ensure_ascii=False, default=str),
    }
    # NSE quote values are a current snapshot, not the final historical candle.
    return row


def _index_rows(payload, now, retrieved_at, selected):
    records = payload.get("data", []) if isinstance(payload, dict) else []
    rows = []
    for item in records:
        if not isinstance(item, dict):
            continue
        name = _first(item, "index", "indexSymbol", "indexName")
        if not name or (selected is not None and str(name).strip().upper() not in selected):
            continue
        rows.append({
            "record_type": "INDEX",
            "symbol": str(name).strip(),
            "series": None,
            "date": now.strftime("%Y-%m-%d"),
            "retrieved_at": retrieved_at,
            "market_data_time": None,
            "market_phase": _market_phase(now),
            "data_status": "INDEX_SNAPSHOT_TIME_UNAVAILABLE",
            "open": _number(_first(item, "open")),
            "high": _number(_first(item, "high")),
            "low": _number(_first(item, "low")),
            "last_price": _number(_first(item, "last", "indexValue")),
            "previous_close": _number(_first(item, "previousClose", "prevClose")),
            # NSE index feed does not provide stock traded volume.
            "volume": None,
            "preopen_iep": None,
            "preopen_final_price": None,
            "preopen_previous_close": None,
            "preopen_buy_quantity": None,
            "preopen_sell_quantity": None,
            "preopen_traded_quantity": None,
            "preopen_market_data_time": None,
            "preopen_status": "NOT_APPLICABLE",
            "payload": json.dumps(item, ensure_ascii=False, default=str),
        })
    return rows


def _save_live_rows(rows, cache_path):
    con = sqlite3.connect(cache_path)
    try:
        con.execute("""
            CREATE TABLE IF NOT EXISTS live_ohlcv_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                record_type TEXT NOT NULL,
                symbol TEXT NOT NULL,
                snapshot_date TEXT NOT NULL,
                retrieved_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )
        """)
        con.executemany("""
            INSERT INTO live_ohlcv_snapshots
                (record_type, symbol, snapshot_date, retrieved_at, payload)
            VALUES (?, ?, ?, ?, ?)
        """, [
            (r["record_type"], r["symbol"], r["date"], r["retrieved_at"],
             json.dumps(r, ensure_ascii=False, default=str))
            for r in rows
        ])
        con.commit()
    finally:
        con.close()


async def download_live_ohlcv(
    stock_symbols=None,
    *,
    index_names=None,
    include_indices=True,
    max_concurrent=8,
    cache_path="nse_history_cache.sqlite3",
    save=True,
    verbose=False,
):
    """Return a separate DataFrame with NSE pre-open fields and current quote OHLC.

    Pass stock_symbols explicitly to control quote requests, e.g.
    ["RELIANCE", "TCS"]. Index rows are optional. Index volume is left blank
    because the allIndices feed is not stock traded-volume data.
    """
    if isinstance(stock_symbols, str):
        stock_symbols = [stock_symbols]
    stock_symbols = list(dict.fromkeys(
        str(x).strip().upper() for x in (stock_symbols or []) if str(x).strip()
    ))
    if max_concurrent < 1:
        raise ValueError("max_concurrent must be at least 1")

    now = datetime.now(IST)
    retrieved_at = now.strftime("%Y-%m-%d %H:%M:%S")
    timeout = aiohttp.ClientTimeout(total=45)
    connector = aiohttp.TCPConnector(limit=max_concurrent)
    rows = []
    failures = []

    async with aiohttp.ClientSession(
        headers=HEADERS, timeout=timeout, connector=connector
    ) as session:
        async with session.get(NSE_HOME) as response:
            response.raise_for_status()
        await asyncio.sleep(0.25)

        preopen = {}
        try:
            async with session.get(NSE_PREOPEN_URL, params={"key": "ALL"}) as response:
                response.raise_for_status()
                preopen = _preopen_map(await response.json(content_type=None))
        except Exception as exc:
            if verbose:
                print(f"Pre-open feed unavailable: {exc}")

        semaphore = asyncio.Semaphore(max_concurrent)

        async def fetch_one(symbol):
            async with semaphore:
                try:
                    async with session.get(NSE_QUOTE_URL, params={"symbol": symbol}) as response:
                        response.raise_for_status()
                        data = await response.json(content_type=None)
                    if not isinstance(data, dict) or not data.get("priceInfo"):
                        raise ValueError("NSE quote response has no priceInfo")
                    return _quote_row(symbol, data, preopen.get(symbol, {}), now, retrieved_at)
                except Exception as exc:
                    failures.append((symbol, str(exc)))
                    return None

        if stock_symbols:
            results = await asyncio.gather(*(fetch_one(s) for s in stock_symbols))
            rows.extend(r for r in results if r is not None)

        if include_indices:
            try:
                async with session.get(NSE_INDICES_URL) as response:
                    response.raise_for_status()
                    index_payload = await response.json(content_type=None)
                selected = (
                    {str(x).strip().upper() for x in index_names}
                    if index_names is not None else None
                )
                rows.extend(_index_rows(index_payload, now, retrieved_at, selected))
            except Exception as exc:
                if verbose:
                    print(f"Index feed unavailable: {exc}")

    columns = [
        "record_type", "symbol", "series", "date", "retrieved_at",
        "market_data_time", "market_phase", "data_status",
        "open", "high", "low", "last_price", "previous_close", "volume",
        "preopen_iep", "preopen_final_price", "preopen_previous_close",
        "preopen_buy_quantity", "preopen_sell_quantity", "preopen_traded_quantity",
        "preopen_market_data_time", "preopen_status", "payload"
    ]
    result = pd.DataFrame(rows, columns=columns)
    numeric = [
        "open", "high", "low", "last_price", "previous_close", "volume",
        "preopen_iep", "preopen_final_price", "preopen_previous_close",
        "preopen_buy_quantity", "preopen_sell_quantity", "preopen_traded_quantity",
    ]
    for column in numeric:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    if save and rows:
        _save_live_rows(rows, cache_path)

    if verbose:
        print(f"Live snapshot: {len(result)} rows")
        print(f"Market phase: {_market_phase(now)} | Retrieved: {retrieved_at} IST")
        print(f"Stock quote failures: {len(failures)}")
        for symbol, error in failures[:10]:
            print(f"  {symbol}: {error}")
        if len(failures) > 10:
            print(f"  ... and {len(failures) - 10} more")

    return result
