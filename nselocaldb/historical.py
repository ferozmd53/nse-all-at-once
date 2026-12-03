import asyncio
import aiohttp
import pandas as pd
import sqlite3
import json
import base64
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from curl_cffi import requests as chart_requests

pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)
pd.set_option('display.max_colwidth', None)

HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "accept-language": "en-US,en;q=0.9",
    "accept": "application/json,text/plain,*/*"
}

CHART_BASE = "https://charting.nseindia.in"
CHART_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": CHART_BASE,
    "Referer": CHART_BASE + "/",
}
IST = ZoneInfo("Asia/Kolkata")
STOCK_COLUMNS = [
    "symbol", "series", "date", "open", "high", "low", "close",
    "ltp", "prev_close", "volume", "value", "deliverable",
    "deliverable_percent", "vwap", "trades"
]


def _charting_timestamp(value):
    """Convert an NSE Charting API timestamp (seconds or milliseconds) to IST."""
    stamp = float(value)
    if stamp > 10_000_000_000:
        stamp /= 1000.0
    return datetime.fromtimestamp(stamp, tz=timezone.utc).astimezone(IST)


def _charting_symbol_info(session, symbol):
    """Resolve a stock symbol to the NSE Charting API symbol and scrip code."""
    response = session.get(
        CHART_BASE + "/v1/exchanges/symbolsDynamic",
        params={"symbol": symbol, "segment": "EQ"},
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()

    if not isinstance(payload, dict) or not payload.get("data"):
        raise ValueError(f"NSE Charting symbol lookup returned no result for {symbol}")

    matches = payload["data"]
    wanted = str(symbol).upper()
    exact = [
        item for item in matches
        if str(item.get("symbol", "")).upper() == wanted
    ]
    if not exact and not wanted.endswith("-EQ"):
        exact = [
            item for item in matches
            if str(item.get("symbol", "")).upper() == wanted + "-EQ"
        ]

    info = (exact or matches)[0]
    for key in ("symbol", "scripcode", "type"):
        if key not in info:
            raise ValueError(f"NSE symbol response missing {key} for {symbol}")
    return info


def _charting_rows(payload):
    """Extract candle rows from the NSE Charting API response."""
    if isinstance(payload, dict):
        if payload.get("status") is False:
            raise ValueError(f"NSE Charting API error: {payload}")
        rows = payload.get("data", payload.get("candles", []))
        if isinstance(rows, dict):
            rows = rows.get("data", rows.get("candles", []))
    else:
        rows = payload

    if not isinstance(rows, list):
        raise ValueError("Unexpected NSE Charting candle response format")
    return rows


def _charting_stock_frame(payload, requested_symbol, start_dt, end_dt):
    """Convert NSE Charting daily candles to the package's existing stock schema."""
    records = []

    for row in _charting_rows(payload):
        try:
            if isinstance(row, dict):
                values = {str(key).lower(): value for key, value in row.items()}
                stamp = next(
                    (values[key] for key in ("time", "timestamp", "date", "datetime", "t") if key in values),
                    None,
                )
                open_value = next((values[key] for key in ("open", "o") if key in values), None)
                high_value = next((values[key] for key in ("high", "h") if key in values), None)
                low_value = next((values[key] for key in ("low", "l") if key in values), None)
                close_value = next((values[key] for key in ("close", "c") if key in values), None)
                volume_value = next((values[key] for key in ("volume", "vol", "v") if key in values), 0)
            elif isinstance(row, (list, tuple)) and len(row) >= 6:
                stamp, open_value, high_value, low_value, close_value, volume_value = row[:6]
            else:
                continue

            if stamp is None:
                continue

            candle_dt = _charting_timestamp(stamp)
            if candle_dt.date() < start_dt.date() or candle_dt.date() > end_dt.date():
                continue

            records.append({
                "symbol": requested_symbol,
                "series": "EQ",
                "date": candle_dt.strftime("%d-%b-%Y"),
                "open": pd.to_numeric(open_value, errors="coerce"),
                "high": pd.to_numeric(high_value, errors="coerce"),
                "low": pd.to_numeric(low_value, errors="coerce"),
                "close": pd.to_numeric(close_value, errors="coerce"),
                "ltp": pd.NA,
                "prev_close": pd.NA,
                "volume": pd.to_numeric(volume_value, errors="coerce"),
                "value": pd.NA,
                "deliverable": pd.NA,
                "deliverable_percent": pd.NA,
                "vwap": pd.NA,
                "trades": pd.NA,
            })
        except (TypeError, ValueError, OverflowError):
            continue

    if not records:
        return pd.DataFrame(columns=STOCK_COLUMNS)

    frame = pd.DataFrame(records, columns=STOCK_COLUMNS)
    frame = frame.drop_duplicates(subset=["date"], keep="last")
    frame["_date_sort"] = pd.to_datetime(frame["date"], format="%d-%b-%Y", errors="coerce")
    frame = frame.dropna(subset=["_date_sort"]).sort_values("_date_sort")
    return frame.drop(columns=["_date_sort"]).reset_index(drop=True)


def _download_one_charting_stock(symbol, start, end):
    """One full-range daily request for one symbol using NSE Charting API."""
    start_dt = datetime.strptime(start, "%d-%m-%Y").replace(tzinfo=IST)
    end_dt = datetime.strptime(end, "%d-%m-%Y").replace(
        hour=23, minute=59, second=59, tzinfo=IST
    )

    session = chart_requests.Session(impersonate="chrome120")
    session.headers.update(CHART_HEADERS)

    try:
        # Initialise one browser-like session for the charting API.
        session.get("https://www.nseindia.com", timeout=20)
        home = session.get(CHART_BASE + "/", timeout=20)
        home.raise_for_status()

        info = _charting_symbol_info(session, symbol)

        token_text = f"{info['scripcode']}-{datetime.now(IST).strftime('%d%m%Y')}"
        token = base64.b64encode(token_text.encode("utf-8")).decode("ascii")

        params = {
            "fromDate": int(start_dt.timestamp()),
            "toDate": int(end_dt.timestamp()),
            "symbol": info["symbol"],
            "token": token,
            "symbolType": info["type"],
            "chartType": "D",
            "timeInterval": 1,
        }

        response = session.get(
            CHART_BASE + "/v1/charts/symbolHistoricalData",
            params=params,
            timeout=60,
        )
        response.raise_for_status()

        frame = _charting_stock_frame(
            response.json(), symbol, start_dt, end_dt
        )
        return symbol, frame, None

    except Exception as exc:
        return symbol, pd.DataFrame(columns=STOCK_COLUMNS), str(exc)
    finally:
        session.close()


async def download_historical(symbols, start, end, extra_days=10, max_concurrent=50, verbose=False):
    """
    Download daily stock OHLCV history from NSE Charting API.

    Public function name, arguments, return order and DataFrame columns are
    preserved. Each symbol is requested in one full date-range API call.
    """
    if isinstance(symbols, str):
        symbols = [symbols]
    symbols = [str(symbol).strip() for symbol in symbols if str(symbol).strip()]
    if not symbols:
        return []

    if end is None:
        end = (datetime.now(IST) - timedelta(days=1)).strftime("%d-%m-%Y")
    if start is None:
        start = (datetime.now(IST) - timedelta(days=5000)).strftime("%d-%m-%Y")

    user_start = datetime.strptime(start, "%d-%m-%Y")
    user_end = datetime.strptime(end, "%d-%m-%Y")
    if user_start > user_end:
        raise ValueError("start date must be on or before end date")

    expanded_start = user_start - timedelta(days=extra_days)
    request_start = expanded_start.strftime("%d-%m-%Y")

    results_by_symbol = {}
    workers = max(1, min(int(max_concurrent), len(symbols)))

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(
                _download_one_charting_stock,
                symbol,
                request_start,
                user_end.strftime("%d-%m-%Y"),
            ): symbol
            for symbol in symbols
        }

        for future in as_completed(futures):
            symbol, frame, error = future.result()
            if error and verbose:
                print(f"{symbol}: NSE Charting download failed: {error}")
            elif verbose:
                print(f"{symbol}: downloaded {len(frame)} daily candles")
            results_by_symbol[symbol] = frame

    output = []
    for symbol in symbols:
        frame = results_by_symbol.get(symbol, pd.DataFrame(columns=STOCK_COLUMNS))
        if not frame.empty:
            dates = pd.to_datetime(frame["date"], format="%d-%b-%Y", errors="coerce")
            frame = frame.loc[
                (dates >= user_start) & (dates <= user_end)
            ].copy()
            frame = frame.reset_index(drop=True)
        output.append(frame)

    return output


# ---------------------------------------------------------------------------
# NSE HISTORICAL INDEX DATA
# ---------------------------------------------------------------------------

async def fetch_index_history(session, index_name, start, end):
    """Fetch historical daily OHLC data for one NSE index."""
    url = "https://www.nseindia.com/api/historicalOR/indicesHistory"

    api_index_names = [index_name]
    if index_name.upper() == "NIFTY FINANCIAL SERVICES":
        api_index_names = ["NIFTY FIN SERVICE", "NIFTY FINANCIAL SERVICES"]

    try:
        records = []

        for api_index_name in api_index_names:
            params = {
                "indexType": api_index_name,
                "from": start,
                "to": end
            }

            async with session.get(url, params=params) as response:
                if response.status != 200:
                    continue
                payload = await response.json(content_type=None)

            candidate_records = payload.get("data", []) if isinstance(payload, dict) else []
            if isinstance(candidate_records, dict):
                candidate_records = candidate_records.get("indexCloseOnlineRecords", [])
            if isinstance(candidate_records, list) and candidate_records:
                records = candidate_records
                break

        if not records:
            return index_name, pd.DataFrame()

        df = pd.DataFrame(records)
        df.columns = df.columns.astype(str).str.strip()

        column_mapping = {
            "EOD_TIMESTAMP": "date",
            "EOD_INDEX_NAME": "index_name",
            "EOD_DATE_INDEX": "date",
            "EOD_OPEN_INDEX_VAL": "open",
            "EOD_HIGH_INDEX_VAL": "high",
            "EOD_LOW_INDEX_VAL": "low",
            "EOD_CLOSE_INDEX_VAL": "close",
            "EOD_VOLUME": "volume",
            "EOD_TOT_TRADED_VAL": "turnover",
            "EOD_PE": "pe",
            "EOD_PB": "pb",
            "EOD_DIV_YIELD": "div_yield",
            "INDEX_NAME": "index_name",
            "TIMESTAMP": "date",
            "EOD_DATE": "date",
            "OPEN_INDEX_VAL": "open",
            "HIGH_INDEX_VAL": "high",
            "LOW_INDEX_VAL": "low",
            "CLOSE_INDEX_VAL": "close"
        }
        df = df.rename(columns=column_mapping)

        if "date" not in df.columns:
            return index_name, pd.DataFrame()

        date_values = df["date"].astype(str).str.strip()
        parsed_dates = pd.to_datetime(date_values, format="%d-%b-%Y", errors="coerce")
        missing = parsed_dates.isna()
        for date_format in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
            if missing.any():
                parsed_dates.loc[missing] = pd.to_datetime(
                    date_values.loc[missing], format=date_format, errors="coerce"
                )
                missing = parsed_dates.isna()

        df["date"] = parsed_dates
        df = df.dropna(subset=["date"])
        if df.empty:
            return index_name, pd.DataFrame()

        numeric_cols = [
            "open", "high", "low", "close", "volume",
            "turnover", "pe", "pb", "div_yield"
        ]
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(
                    df[col].astype(str).str.replace(",", "", regex=False).str.strip(),
                    errors="coerce"
                )

        # Use the same output columns as stock history so mixed stock/index
        # results concatenate cleanly without a separate index_name column.
        df["symbol"] = index_name
        df["series"] = "INDEX"
        ordered = [
            "symbol", "series", "date", "open", "high", "low", "close",
            "ltp", "prev_close", "volume", "value", "deliverable",
            "deliverable_percent", "vwap", "trades"
        ]
        for col in ordered:
            if col not in df.columns:
                df[col] = pd.NA
        df = df[ordered]
        # Use empty strings for fields that do not apply to index rows.
        blank_columns = [
            "ltp", "prev_close", "volume", "value", "deliverable",
            "deliverable_percent", "vwap", "trades"
        ]
        for col in blank_columns:
            df[col] = df[col].where(df[col].notna(), "")
        df = df.sort_values("date").drop_duplicates(subset=["date"], keep="last")
        df["date"] = df["date"].dt.strftime("%d-%b-%Y")
        return index_name, df.reset_index(drop=True)

    except Exception as exc:
        return index_name, pd.DataFrame()

async def download_index_historical(
    indices,
    start,
    end,
    max_concurrent=20,
    verbose=False
):
    """
    Download historical daily OHLC data for multiple NSE indices.

    Args:
        indices: List such as ["NIFTY 50", "NIFTY BANK"]
        start: Start date (DD-MM-YYYY)
        end: End date (DD-MM-YYYY)
        max_concurrent: Maximum simultaneous NSE requests
        verbose: Print download progress

    Returns:
        List of DataFrames in the SAME ORDER as indices.
        Main columns: index_name, date, open, high, low, close.
    """
    if isinstance(indices, str):
        indices = [indices]

    if end is None:
        end = (datetime.now() - timedelta(days=1)).strftime("%d-%m-%Y")
    if start is None:
        start = (datetime.now() - timedelta(days=5000)).strftime("%d-%m-%Y")

    user_start = datetime.strptime(start, "%d-%m-%Y")
    user_end = datetime.strptime(end, "%d-%m-%Y")
    if user_start > user_end:
        raise ValueError("start date must be on or before end date")

    # Split requests into one-year windows for reliable NSE responses.
    chunks = []
    chunk_start = user_start
    while chunk_start <= user_end:
        chunk_end = min(chunk_start + timedelta(days=364), user_end)
        chunks.append((
            chunk_start.strftime("%d-%m-%Y"),
            chunk_end.strftime("%d-%m-%Y")
        ))
        chunk_start = chunk_end + timedelta(days=1)

    connector = aiohttp.TCPConnector(limit=max_concurrent)
    timeout = aiohttp.ClientTimeout(total=120)
    index_data = {name: [] for name in indices}

    async with aiohttp.ClientSession(
        headers=HEADERS,
        connector=connector,
        timeout=timeout
    ) as session:
        # Warm up NSE session cookies before calling its API.
        await session.get("https://www.nseindia.com")
        await asyncio.sleep(0.3)
        await session.get("https://www.nseindia.com/report-detail/eq_security")
        await asyncio.sleep(0.3)

        tasks = []
        task_names = []
        for index_name in indices:
            for chunk_start, chunk_end in chunks:
                tasks.append(
                    fetch_index_history(session, index_name, chunk_start, chunk_end)
                )
                task_names.append(index_name)

        # Keep one failed request from crashing the complete download.
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, BaseException):
                continue

            # Every successful task should return (index_name, DataFrame).
            # Ignore malformed/None results safely.
            if not isinstance(result, (tuple, list)) or len(result) != 2:
                continue

            index_name, df = result

            if index_name not in index_data:
                continue

            if isinstance(df, pd.DataFrame) and not df.empty:
                index_data[index_name].append(df)

    output = []
    for index_name in indices:
        if index_data[index_name]:
            merged = pd.concat(index_data[index_name], ignore_index=True)
            merged["date_obj"] = pd.to_datetime(
                merged["date"], format="%d-%b-%Y", errors="coerce"
            )
            merged = merged.dropna(subset=["date_obj"])
            merged = merged.drop_duplicates(subset=["date_obj"], keep="last")
            merged = merged.sort_values("date_obj")

            mask = (
                (merged["date_obj"] >= user_start) &
                (merged["date_obj"] <= user_end)
            )
            merged = merged.loc[mask].drop(columns=["date_obj"])
            merged = merged.reset_index(drop=True)
        else:
            merged = pd.DataFrame(
                columns=["symbol", "series", "date", "open", "high", "low", "close", "ltp", "prev_close", "volume", "value", "deliverable", "deliverable_percent", "vwap", "trades"]
            )

        output.append(merged)
    return output

# ---------------------------------------------------------------------------
# AUTOMATIC STOCK / INDEX HISTORY
# ---------------------------------------------------------------------------

async def _download_market_historical_uncached(
    items,
    start,
    end,
    extra_days=10,
    max_concurrent=50,
    verbose=False
):
    """
    Automatically download stock and index history from the correct NSE API.

    Stock names go to download_historical().
    Index names go to download_index_historical().

    Args:
        items: One name or a list mixing stock symbols and NSE index names.
        start: Start date (DD-MM-YYYY).
        end: End date (DD-MM-YYYY).
        extra_days: Extra days for stock history.
        max_concurrent: Maximum concurrent requests.
        verbose: Print progress.

    Returns:
        List of DataFrames in the SAME ORDER as the supplied items.
    """
    from .symbols import symbols as symbol_catalog

    if isinstance(items, str):
        items = [items]

    items = [str(item).strip() for item in items if str(item).strip()]
    if not items:
        return []

    # NSE's official index list is used to identify index names.
    known_indices = set(
        symbol_catalog.indices().get("symbol", pd.Series(dtype=str))
        .dropna()
        .astype(str)
        .str.strip()
    )

    index_items = [name for name in items if name in known_indices]
    stock_items = [name for name in items if name not in known_indices]

    results_by_name = {}

    # 360ONE was previously traded as IIFLWAM. NSE changed the symbol
    # effective 23-Jan-2023, so fetch the old ticker up to 20-Jan-2023
    # and the current ticker from 23-Jan-2023. Return both under 360ONE.
    if "360ONE" in stock_items:
        effective_start = (
            datetime.strptime(start, "%d-%m-%Y")
            if start else datetime.now() - timedelta(days=5000)
        )
        effective_end = (
            datetime.strptime(end, "%d-%m-%Y")
            if end else datetime.now() - timedelta(days=1)
        )
        symbol_change_date = datetime.strptime("23-01-2023", "%d-%m-%Y")
        old_symbol_last_date = datetime.strptime("20-01-2023", "%d-%m-%Y")
        history_parts = []

        if effective_start <= old_symbol_last_date:
            old_end = min(effective_end, old_symbol_last_date)
            old_result = await download_historical(
                symbols=["IIFLWAM"],
                start=effective_start.strftime("%d-%m-%Y"),
                end=old_end.strftime("%d-%m-%Y"),
                extra_days=extra_days,
                max_concurrent=max_concurrent,
                verbose=verbose
            )
            if old_result and not old_result[0].empty:
                old_df = old_result[0].copy()
                old_df["symbol"] = "360ONE"
                old_df["series"] = "EQ"
                history_parts.append(old_df)

        if effective_end >= symbol_change_date:
            new_start = max(effective_start, symbol_change_date)
            new_result = await download_historical(
                symbols=["360ONE"],
                start=new_start.strftime("%d-%m-%Y"),
                end=effective_end.strftime("%d-%m-%Y"),
                extra_days=extra_days,
                max_concurrent=max_concurrent,
                verbose=verbose
            )
            if new_result and not new_result[0].empty:
                new_df = new_result[0].copy()
                new_df["symbol"] = "360ONE"
                new_df["series"] = "EQ"
                history_parts.append(new_df)

        if history_parts:
            combined_360one = pd.concat(history_parts, ignore_index=True)
            combined_360one["_date_sort"] = pd.to_datetime(
                combined_360one["date"], format="%d-%b-%Y", errors="coerce"
            )
            combined_360one = combined_360one.dropna(subset=["_date_sort"])
            combined_360one = combined_360one.drop_duplicates(
                subset=["_date_sort"], keep="last"
            )
            combined_360one = combined_360one.sort_values("_date_sort")
            combined_360one = combined_360one.drop(columns=["_date_sort"])
            results_by_name["360ONE"] = combined_360one.reset_index(drop=True)
        else:
            results_by_name["360ONE"] = pd.DataFrame()

        stock_items.remove("360ONE")

    if stock_items:
        stock_results = await download_historical(
            symbols=stock_items,
            start=start,
            end=end,
            extra_days=extra_days,
            max_concurrent=max_concurrent,
            verbose=verbose
        )
        results_by_name.update(zip(stock_items, stock_results))

    if index_items:
        index_results = await download_index_historical(
            indices=index_items,
            start=start,
            end=end,
            max_concurrent=max_concurrent,
            verbose=verbose
        )
        results_by_name.update(zip(index_items, index_results))

    # Keep the exact order requested by the caller.
    return [results_by_name.get(name, pd.DataFrame()) for name in items]



# ---------------------------------------------------------------------------
# SQLITE CACHE FOR MARKET HISTORY
# ---------------------------------------------------------------------------

def _cache_date(value):
    """Convert supported date values to YYYY-MM-DD for stable SQLite keys."""
    parsed = pd.to_datetime(value, dayfirst=True, errors="coerce")
    if pd.isna(parsed):
        raise ValueError(f"Invalid date for SQLite cache: {value}")
    return parsed.strftime("%Y-%m-%d")


def _validate_market_frame(df):
    """Drop malformed OHLC rows and duplicate dates before caching/returning."""
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df.copy(), {
            "invalid_ohlc": 0, "duplicates": 0, "invalid_dates": 0
        }
    work = df.copy()
    stats = {"invalid_ohlc": 0, "duplicates": 0, "invalid_dates": 0}
    if "date" not in work.columns:
        return pd.DataFrame(), stats
    parsed = pd.to_datetime(work["date"], dayfirst=True, errors="coerce")
    bad_dates = parsed.isna()
    stats["invalid_dates"] = int(bad_dates.sum())
    work = work.loc[~bad_dates].copy()
    parsed = parsed.loc[~bad_dates]
    work["_validation_date"] = parsed.dt.strftime("%Y-%m-%d")
    required = ["open", "high", "low", "close"]
    if all(column in work.columns for column in required):
        values = work[required].apply(pd.to_numeric, errors="coerce")
        valid = (
            values.notna().all(axis=1)
            & values["open"].gt(0)
            & values["close"].gt(0)
            & values["high"].ge(values[["open", "low", "close"]].max(axis=1))
            & values["low"].le(values[["open", "high", "close"]].min(axis=1))
        )
        stats["invalid_ohlc"] = int((~valid).sum())
        work = work.loc[valid].copy()
    duplicate_key = ["_validation_date"]
    if "symbol" in work.columns:
        duplicate_key.insert(0, "symbol")
    before = len(work)
    work = work.drop_duplicates(subset=duplicate_key, keep="last")
    stats["duplicates"] = before - len(work)
    work = work.sort_values("_validation_date").drop(columns=["_validation_date"])
    return work.reset_index(drop=True), stats


def _cache_connect(cache_path):
    connection = sqlite3.connect(cache_path, timeout=30)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS candles (
            item TEXT NOT NULL,
            candle_date TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (item, candle_date)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS coverage (
            item TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            PRIMARY KEY (item, start_date, end_date)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS cache_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    # Repair old broad coverage entries from candles already stored. Keep all
    # cached candle rows, but stop treating unreturned range edges as complete.
    version = connection.execute(
        "SELECT value FROM cache_meta WHERE key='coverage_span_v2'"
    ).fetchone()
    if not version:
        connection.execute("DELETE FROM coverage")
        connection.execute("""
            INSERT OR IGNORE INTO coverage (item, start_date, end_date)
            SELECT item, MIN(candle_date), MAX(candle_date)
            FROM candles GROUP BY item
        """)
        connection.execute(
            "INSERT OR REPLACE INTO cache_meta (key, value) VALUES ('coverage_span_v2', '1')"
        )
    connection.commit()
    return connection


def _cache_missing_ranges(connection, item, start_date, end_date):
    rows = connection.execute(
        """
        SELECT start_date, end_date FROM coverage
        WHERE item = ? AND end_date >= ? AND start_date <= ?
        ORDER BY start_date
        """,
        (item, start_date, end_date)
    ).fetchall()

    cursor = datetime.strptime(start_date, "%Y-%m-%d").date()
    finish = datetime.strptime(end_date, "%Y-%m-%d").date()
    missing = []

    for covered_start, covered_end in rows:
        covered_start = datetime.strptime(covered_start, "%Y-%m-%d").date()
        covered_end = datetime.strptime(covered_end, "%Y-%m-%d").date()

        if covered_end < cursor:
            continue
        if covered_start > finish:
            break

        if covered_start > cursor:
            missing.append((cursor, min(finish, covered_start - timedelta(days=1))))

        cursor = max(cursor, covered_end + timedelta(days=1))
        if cursor > finish:
            break

    if cursor <= finish:
        missing.append((cursor, finish))

    return [
        (a.strftime("%d-%m-%Y"), b.strftime("%d-%m-%Y"))
        for a, b in missing if a <= b
    ]


def _cache_read(connection, item, start_date, end_date):
    rows = connection.execute(
        """
        SELECT payload FROM candles
        WHERE item = ? AND candle_date >= ? AND candle_date <= ?
        ORDER BY candle_date
        """,
        (item, start_date, end_date)
    ).fetchall()

    if not rows:
        return pd.DataFrame()

    records = [json.loads(row[0]) for row in rows]
    return pd.DataFrame(records)


def _cache_write(connection, item, df, start_date, end_date):
    if df is None or df.empty or "date" not in df.columns:
        return False
    df, _validation = _validate_market_frame(df)
    if df.empty:
        return False
    returned_dates = pd.to_datetime(df["date"], dayfirst=True, errors="coerce").dropna()
    if returned_dates.empty:
        return False
    actual_start = returned_dates.min().strftime("%Y-%m-%d")
    actual_end = returned_dates.max().strftime("%Y-%m-%d")

    for _, row in df.iterrows():
        record = row.to_dict()
        candle_date = _cache_date(record["date"])
        payload = json.dumps(record, default=str, ensure_ascii=False)
        connection.execute(
            """
            INSERT OR REPLACE INTO candles (item, candle_date, payload)
            VALUES (?, ?, ?)
            """,
            (item, candle_date, payload)
        )

    # Cover only the date span actually returned by NSE. Truncated response
    # edges remain uncovered and will be requested on a later run.
    connection.execute(
        """
        INSERT OR IGNORE INTO coverage (item, start_date, end_date)
        VALUES (?, ?, ?)
        """,
        (item, actual_start, actual_end)
    )
    connection.commit()
    return True


async def download_market_historical(
    items,
    start,
    end,
    extra_days=10,
    max_concurrent=50,
    verbose=False,
    use_cache=True,
    cache_path="nse_history_cache.sqlite3"
):
    """
    Download stock/index history using a persistent SQLite cache.

    Existing cached date ranges are read locally. Only date ranges not already
    covered in SQLite are requested from NSE. The cache is stored in
    nse_history_cache.sqlite3 in the current working directory by default.

    Set use_cache=False to force a fresh download.
    """
    if not use_cache:
        return await _download_market_historical_uncached(
            items=items,
            start=start,
            end=end,
            extra_days=extra_days,
            max_concurrent=max_concurrent,
            verbose=verbose
        )

    if isinstance(items, str):
        items = [items]
    items = [str(item).strip() for item in items if str(item).strip()]
    if not items:
        return []

    if end is None:
        end = (datetime.now() - timedelta(days=1)).strftime("%d-%m-%Y")
    if start is None:
        start = (datetime.now() - timedelta(days=5000)).strftime("%d-%m-%Y")

    requested_start = _cache_date(start)
    requested_end = _cache_date(end)
    if requested_start > requested_end:
        raise ValueError("start date must be on or before end date")

    connection = _cache_connect(cache_path)
    try:
        # Older cache versions may have marked the entire requested 360ONE
        # range as covered even though NSE only returned rows from Jan-2023.
        # Keep the post-symbol-change coverage, but re-fetch the IIFLWAM era.
        boundary = "2023-01-23"
        old_coverage = connection.execute(
            """
            SELECT start_date, end_date FROM coverage
            WHERE item = '360ONE' AND start_date < ? AND end_date >= ?
            """,
            (boundary, boundary)
        ).fetchall()
        for covered_start, covered_end in old_coverage:
            connection.execute(
                """
                DELETE FROM coverage
                WHERE item = '360ONE' AND start_date = ? AND end_date = ?
                """,
                (covered_start, covered_end)
            )
            if covered_end >= boundary:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO coverage (item, start_date, end_date)
                    VALUES ('360ONE', ?, ?)
                    """,
                    (boundary, covered_end)
                )
        connection.commit()

        # The stock source has changed from NSE's CSV endpoint to the
        # NSE Charting API. Invalidate old stock coverage once per symbol,
        # including symbols first requested in a later run. Preserve index
        # coverage and existing candle rows until fresh data replaces them.
        source_version = "nse_charting_daily_v1"
        from .symbols import symbols as symbol_catalog
        known_indices = set(
            symbol_catalog.indices().get("symbol", pd.Series(dtype=str))
            .dropna().astype(str).str.strip()
        )

        for item in items:
            if item in known_indices:
                continue
            meta_key = "stock_history_source:" + item
            version_row = connection.execute(
                "SELECT value FROM cache_meta WHERE key = ?", (meta_key,)
            ).fetchone()
            if not version_row or version_row[0] != source_version:
                connection.execute(
                    "DELETE FROM coverage WHERE item = ?", (item,)
                )
                connection.execute(
                    "INSERT OR REPLACE INTO cache_meta (key, value) VALUES (?, ?)",
                    (meta_key, source_version)
                )
        connection.commit()

        # Group symbols that have the same missing date range. This allows
        # one shared batch call to download several symbols concurrently,
        # rather than warming up a separate NSE session for each symbol.
        range_groups = {}
        for item in items:
            missing_ranges = _cache_missing_ranges(
                connection, item, requested_start, requested_end
            )
            for missing_start, missing_end in missing_ranges:
                range_groups.setdefault((missing_start, missing_end), []).append(item)

        for (missing_start, missing_end), group_items in range_groups.items():
            fresh_results = await _download_market_historical_uncached(
                items=group_items,
                start=missing_start,
                end=missing_end,
                extra_days=extra_days,
                max_concurrent=max_concurrent,
                verbose=verbose
            )

            for item, fresh_df in zip(group_items, fresh_results):
                if fresh_df is not None and not fresh_df.empty:
                    clean_df, validation = _validate_market_frame(fresh_df)
                    if verbose and any(validation.values()):
                        print(
                            f"{item}: data validation | "
                            f"invalid OHLC: {validation['invalid_ohlc']} | "
                            f"duplicate dates: {validation['duplicates']} | "
                            f"invalid dates: {validation['invalid_dates']}"
                        )
                    _cache_write(
                        connection,
                        item,
                        clean_df,
                        _cache_date(missing_start),
                        _cache_date(missing_end)
                    )

        output = []
        for item in items:
            cached = _cache_read(
                connection, item, requested_start, requested_end
            )

            if not cached.empty and "date" in cached.columns:
                cached, validation = _validate_market_frame(cached)
                if verbose and any(validation.values()):
                    print(
                        f"{item}: cached-data validation | "
                        f"invalid OHLC: {validation['invalid_ohlc']} | "
                        f"duplicate dates: {validation['duplicates']} | "
                        f"invalid dates: {validation['invalid_dates']}"
                    )
            output.append(cached)

        return output
    finally:
        connection.close()
