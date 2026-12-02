"""Clean NSE current-day quote + pre-open DataFrame.

Output OHLCV column names/order follow download_market_historical().
Snapshots are stored separately and never alter historical candles/coverage.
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
NSE_BULK_EQUITY_URL = "https://www.nseindia.com/api/equity-stockIndices"


def _market_phase(now):
    minute = now.hour * 60 + now.minute
    if 9 * 60 <= minute < 9 * 60 + 15:
        return "PREOPEN"
    if 9 * 60 + 15 <= minute < 15 * 60 + 30:
        return "LIVE"
    return "CLOSED"


def _nse_headers():
    headers = dict(HEADERS)
    headers.update({
        "accept": "application/json, text/plain, */*",
        "referer": "https://www.nseindia.com/market-data/live-equity-market",
        "origin": NSE_HOME,
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
    })
    return headers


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
        source_time = _parse_nse_time(_first(pre, "lastUpdateTime", "last_updated_time"))
        result[str(symbol).strip().upper()] = {
            "preopen_iep": _number(_first(pre, "IEP", "iep")),
            "preopen_final_price": _number(_first(pre, "finalPrice", "final_price")),
            "preopen_previous_close": _number(_first(metadata, "previousClose", "prevClose")),
            "preopen_buy_quantity": _number(_first(pre, "totalBuyQuantity", "totalBuyQty")),
            "preopen_sell_quantity": _number(_first(pre, "totalSellQuantity", "totalSellQty")),
            "preopen_traded_quantity": _number(_first(pre, "totalTradedVolume", "totalTradedQuantity")),
            "preopen_market_data_time": (
                source_time.strftime("%Y-%m-%d %H:%M:%S") if source_time else None
            ),
            "_source_time": source_time,
        }
    return result


def _clean_stock_row(symbol, item, preopen, now, retrieved_at):
    # equity-stockIndices and quote-equity use slightly different field names.
    price = item.get("priceInfo") or {}
    day = price.get("intraDayHighLow") or {}
    trade = (item.get("marketDeptOrderBook") or {}).get("tradeInfo") or {}
    metadata = item.get("metadata") or {}

    open_value = _first(item, "open", "openPrice")
    high_value = _first(item, "dayHigh", "high", "highPrice")
    low_value = _first(item, "dayLow", "low", "lowPrice")
    last_value = _first(item, "lastPrice", "last", "ltp")
    prev_value = _first(item, "previousClose", "prevClose")
    volume_value = _first(item, "totalTradedVolume", "totalTradedQty")
    value_value = _first(item, "totalTradedValue", "totalTradedValueRs")
    series = _first(item, "series") or _first(metadata, "series") or "EQ"

    # quote-equity nested response takes precedence where available.
    open_value = _first(price, "open") or open_value
    high_value = _first(day, "max", "high") or high_value
    low_value = _first(day, "min", "low") or low_value
    last_value = _first(price, "lastPrice") or last_value
    prev_value = _first(price, "previousClose") or prev_value
    volume_value = _first(trade, "totalTradedVolume", "totalTradedQuantity") or volume_value

    phase = _market_phase(now)
    source_time = _parse_nse_time(
        _first(metadata, "lastUpdateTime", "lastUpdate")
    )
    pre_time = preopen.get("_source_time")
    row = {
        "symbol": symbol,
        "series": series,
        "date": now.strftime("%d-%b-%Y"),
        "open": _number(open_value),
        "high": _number(high_value),
        "low": _number(low_value),
        # Historical schema's close column carries the current last traded price
        # in this intraday snapshot. data_status labels it as a live snapshot.
        "close": _number(last_value),
        "volume": _number(volume_value),
        "value": _number(value_value),
        "deliverable": None,
        "deliverable_percent": None,
        "vwap": _number(_first(item, "totalTradedValue", "averagePrice", "vwap")),
        "trades": _number(_first(trade, "totalTradedCount", "numberOfTrades")),
        "record_type": "STOCK",
        "data_status": (
            "LIVE_QUOTE" if phase == "LIVE"
            else "PREOPEN_OR_NO_REGULAR_CANDLE" if phase == "PREOPEN"
            else "POST_SESSION_QUOTE_NOT_FINAL_HISTORY"
        ),
        "market_phase": phase,
        "retrieved_at": retrieved_at,
        "market_data_time": source_time.strftime("%Y-%m-%d %H:%M:%S") if source_time else None,
        "preopen_iep": preopen.get("preopen_iep"),
        "preopen_final_price": preopen.get("preopen_final_price"),
        "preopen_previous_close": preopen.get("preopen_previous_close"),
        "preopen_buy_quantity": preopen.get("preopen_buy_quantity"),
        "preopen_sell_quantity": preopen.get("preopen_sell_quantity"),
        "preopen_traded_quantity": preopen.get("preopen_traded_quantity"),
        "preopen_market_data_time": preopen.get("preopen_market_data_time"),
        "preopen_status": _snapshot_status(now, pre_time),
    }
    return row


def _index_rows(payload, now, retrieved_at, selected):
    records = payload.get("data", []) if isinstance(payload, dict) else []
    rows = []
    for item in records:
        if not isinstance(item, dict):
            continue
        name = _first(item, "index", "indexSymbol", "indexName")
        if not name:
            continue
        name = str(name).strip()
        if selected is not None and name.upper() not in selected:
            continue
        rows.append({
            "symbol": name,
            "series": "INDEX",
            "date": now.strftime("%d-%b-%Y"),
            "open": _number(_first(item, "open")),
            "high": _number(_first(item, "high")),
            "low": _number(_first(item, "low")),
            "close": _number(_first(item, "last", "indexValue")),
            "volume": None,
            "value": None,
            "deliverable": None,
            "deliverable_percent": None,
            "vwap": None,
            "trades": None,
            "record_type": "INDEX",
            "data_status": "INDEX_SNAPSHOT",
            "market_phase": _market_phase(now),
            "retrieved_at": retrieved_at,
            "market_data_time": None,
            "preopen_iep": None,
            "preopen_final_price": None,
            "preopen_previous_close": _number(_first(item, "previousClose", "prevClose")),
            "preopen_buy_quantity": None,
            "preopen_sell_quantity": None,
            "preopen_traded_quantity": None,
            "preopen_market_data_time": None,
            "preopen_status": "NOT_APPLICABLE",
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
    """Return a clean DataFrame with historical-style OHLCV columns.

    Stock quote data is first obtained from NSE's bulk NIFTY 500 equity feed
    (one request). Individual quote-equity requests are attempted only for
    requested symbols missing from that bulk response. Pre-open values are
    kept in separate preopen_* columns.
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
    headers = _nse_headers()

    async with aiohttp.ClientSession(
        headers=headers, timeout=timeout, connector=connector
    ) as session:
        async with session.get(NSE_HOME) as response:
            response.raise_for_status()
        await asyncio.sleep(0.5)
        # Warm the NSE market-data route in the same cookie session.
        try:
            async with session.get(
                "https://www.nseindia.com/market-data/live-equity-market"
            ) as response:
                response.raise_for_status()
        except Exception:
            pass

        preopen = {}
        try:
            async with session.get(NSE_PREOPEN_URL, params={"key": "ALL"}) as response:
                response.raise_for_status()
                preopen = _preopen_map(await response.json(content_type=None))
        except Exception as exc:
            if verbose:
                print(f"Pre-open feed unavailable: {exc}")

        selected = set(stock_symbols)
        quote_map = {}
        if stock_symbols:
            # Bulk feed avoids one request per symbol and is less likely to
            # trigger NSE's per-symbol quote endpoint protection.
            try:
                async with session.get(
                    NSE_BULK_EQUITY_URL, params={"index": "NIFTY 500"}
                ) as response:
                    response.raise_for_status()
                    bulk = await response.json(content_type=None)
                for item in bulk.get("data", []) if isinstance(bulk, dict) else []:
                    if not isinstance(item, dict):
                        continue
                    sym = _first(item, "symbol")
                    if sym and str(sym).strip().upper() in selected:
                        quote_map[str(sym).strip().upper()] = item
            except Exception as exc:
                if verbose:
                    print(f"NSE bulk equity feed unavailable: {exc}")

            missing = [s for s in stock_symbols if s not in quote_map]
            semaphore = asyncio.Semaphore(max_concurrent)

            async def fetch_one(symbol):
                async with semaphore:
                    try:
                        async with session.get(
                            NSE_QUOTE_URL, params={"symbol": symbol}
                        ) as response:
                            response.raise_for_status()
                            data = await response.json(content_type=None)
                        if isinstance(data, dict) and data.get("priceInfo"):
                            quote_map[symbol] = data
                        else:
                            failures.append((symbol, "NSE quote returned no priceInfo"))
                    except Exception as exc:
                        failures.append((symbol, str(exc)))

            await asyncio.gather(*(fetch_one(s) for s in missing))

            for symbol in stock_symbols:
                if symbol in quote_map:
                    rows.append(_clean_stock_row(
                        symbol, quote_map[symbol], preopen.get(symbol, {}),
                        now, retrieved_at
                    ))

        if include_indices:
            try:
                async with session.get(NSE_INDICES_URL) as response:
                    response.raise_for_status()
                    index_payload = await response.json(content_type=None)
                selected_indices = (
                    {str(x).strip().upper() for x in index_names}
                    if index_names is not None else None
                )
                rows.extend(_index_rows(
                    index_payload, now, retrieved_at, selected_indices
                ))
            except Exception as exc:
                if verbose:
                    print(f"Index feed unavailable: {exc}")

    columns = [
        "symbol", "series", "date", "open", "high", "low", "close",
        "volume", "value", "deliverable", "deliverable_percent", "vwap",
        "trades", "record_type", "data_status", "market_phase",
        "retrieved_at", "market_data_time", "preopen_iep",
        "preopen_final_price", "preopen_previous_close",
        "preopen_buy_quantity", "preopen_sell_quantity",
        "preopen_traded_quantity", "preopen_market_data_time",
        "preopen_status",
    ]
    result = pd.DataFrame(rows, columns=columns)
    numeric = [
        "open", "high", "low", "close", "volume", "value", "deliverable",
        "deliverable_percent", "vwap", "trades", "preopen_iep",
        "preopen_final_price", "preopen_previous_close",
        "preopen_buy_quantity", "preopen_sell_quantity",
        "preopen_traded_quantity",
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
