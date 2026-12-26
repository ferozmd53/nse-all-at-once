"""NSE Charting API OHLCV downloader for intraday, daily and weekly candles.

All timeframes use the same endpoint and the same SQLite candle/coverage cache.
Intraday intervals use seconds; daily and weekly use chartType D/W with interval 1.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from .indicators import add_all_timeframe_indicators
from curl_cffi import requests

IST = ZoneInfo("Asia/Kolkata")
CHART_BASE = "https://charting.nseindia.in"
# NSE Charting stamps are IST clock time stored as if it were UTC.
NSE_CHART_OFFSET = 19800  # 5h30m in seconds
INTERVALS = {
    "1m": ("I", 60),
    "5m": ("I", 300),
    "15m": ("I", 900),
    "1h": ("I", 3600),
    "1d": ("D", 1),
    "1w": ("W", 1),
}
COLUMNS = ["symbol", "interval", "date", "open", "high", "low", "close", "volume"]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://charting.nseindia.in",
    "Referer": "https://charting.nseindia.in/",
}


def _as_ist(value, default=None, end_of_day=False):
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc).astimezone(IST)
    date_only = isinstance(value, str) and len(value.strip()) <= 10 and not any(
        marker in value for marker in ("T", ":", " ")
    )
    # ISO dates (YYYY-MM-DD) are year-first; user-entered dates such as
    # DD-MM-YYYY remain day-first. This avoids pandas' dayfirst warning.
    if isinstance(value, str) and len(value.strip()) >= 10 and value.strip()[:4].isdigit() and value.strip()[4:5] == "-":
        parsed = pd.to_datetime(value, dayfirst=False, errors="raise")
    else:
        parsed = pd.to_datetime(value, dayfirst=True, errors="raise")
    if parsed.tzinfo is None:
        result = parsed.to_pydatetime().replace(tzinfo=IST)
    else:
        result = parsed.to_pydatetime().astimezone(IST)
    if end_of_day and date_only:
        result = result.replace(hour=23, minute=59, second=59, microsecond=0)
    return result


def _cache_connect(path):
    con = sqlite3.connect(path, timeout=30)
    con.execute("""
        CREATE TABLE IF NOT EXISTS intraday_candles (
            symbol TEXT NOT NULL,
            interval TEXT NOT NULL,
            candle_time INTEGER NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(symbol, interval, candle_time)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS intraday_coverage (
            symbol TEXT NOT NULL,
            interval TEXT NOT NULL,
            start_time INTEGER NOT NULL,
            end_time INTEGER NOT NULL,
            PRIMARY KEY(symbol, interval, start_time, end_time)
        )
    """)
    con.commit()
    return con


def _missing_ranges(con, symbol, interval, start_ts, end_ts):
    rows = con.execute(
        """SELECT start_time, end_time FROM intraday_coverage
           WHERE symbol=? AND interval=? AND end_time>=? AND start_time<=?
           ORDER BY start_time""",
        (symbol, interval, start_ts, end_ts),
    ).fetchall()
    cursor = start_ts
    missing = []
    for a, b in rows:
        if b < cursor:
            continue
        if a > cursor:
            missing.append((cursor, min(end_ts, a - 1)))
        cursor = max(cursor, b + 1)
        if cursor > end_ts:
            break
    if cursor <= end_ts:
        missing.append((cursor, end_ts))
    return [(a, b) for a, b in missing if a <= b]


def _regular_session(frame):
    """Keep intraday candles starting 09:15 up to before 15:30 IST.

    Daily and weekly rows are returned unchanged.
    """
    if frame.empty:
        return frame
    clock = frame["date"].astype(str).str[11:19]
    keep = frame["interval"].isin(("1d", "1w")) | (
        (clock >= "09:15:00") & (clock < "15:30:00")
    )
    return frame[keep].reset_index(drop=True)


def _normalise_payload(payload, symbol, interval, start_ts=None, end_ts=None):
    if isinstance(payload, dict):
        rows = payload.get("data", [])
        if isinstance(rows, dict):
            rows = rows.get("data", rows.get("candles", []))
    else:
        rows = payload
    if not isinstance(rows, list):
        return pd.DataFrame(columns=COLUMNS)

    records = []
    for row in rows:
        try:
            if isinstance(row, dict):
                lower = {str(k).lower(): v for k, v in row.items()}
                stamp = next((lower[k] for k in ("date", "datetime", "time", "timestamp", "t") if k in lower), None)
                o = next((lower[k] for k in ("open", "o") if k in lower), None)
                h = next((lower[k] for k in ("high", "h") if k in lower), None)
                l = next((lower[k] for k in ("low", "l") if k in lower), None)
                c = next((lower[k] for k in ("close", "c") if k in lower), None)
                v = next((lower[k] for k in ("volume", "vol", "v") if k in lower), 0)
            elif isinstance(row, (list, tuple)) and len(row) >= 6:
                stamp, o, h, l, c, v = row[:6]
            else:
                continue

            if stamp is None:
                continue
            stamp = float(stamp)
            if stamp > 10_000_000_000:
                stamp /= 1000.0
            stamp -= NSE_CHART_OFFSET  # to a true Unix timestamp
            if start_ts is not None and stamp < start_ts:
                continue
            if end_ts is not None and stamp > end_ts:
                continue
            dt = datetime.fromtimestamp(stamp, tz=timezone.utc).astimezone(IST)
            records.append({
                "symbol": symbol,
                "interval": interval,
                "date": dt.strftime(
                    "%Y-%m-%d" if interval in ("1d", "1w")
                    else "%Y-%m-%d %H:%M:%S"
                ),
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "volume": int(float(v or 0)),
                "_timestamp": int(stamp),
            })
        except (TypeError, ValueError, OverflowError):
            continue

    if not records:
        return pd.DataFrame(columns=COLUMNS)
    frame = pd.DataFrame(records)
    frame = frame.drop_duplicates(subset=["_timestamp"], keep="last")
    frame = frame.sort_values("_timestamp").drop(columns=["_timestamp"])
    return frame[COLUMNS].reset_index(drop=True)


def _get_with_http_fallback(session, url, **kwargs):
    """Try the normal browser-like HTTP/2 request, then HTTP/1.1 if it fails."""
    try:
        return session.get(url, **kwargs)
    except Exception as http2_error:
        try:
            # NSE occasionally resets HTTP/2 streams. Keep the same session
            # and cookies, but retry this request over HTTP/1.1.
            return session.get(url, http_version="v1", **kwargs)
        except Exception as http1_error:
            raise ConnectionError(
                f"HTTP/2 request failed ({http2_error}); "
                f"HTTP/1.1 fallback failed ({http1_error})"
            ) from http1_error


def _fetch_symbol_info(session, symbol, segment, base):
    response = _get_with_http_fallback(
        session,
        base + "/v1/exchanges/symbolsDynamic",
        params={"symbol": symbol, "segment": segment},
        timeout=20,
    )
    response.raise_for_status()
    result = response.json()
    if not result.get("status") or not result.get("data"):
        raise ValueError(f"NSE chart symbol search returned no result for {symbol}")
    matches = result["data"]
    wanted = symbol.upper()
    exact = [x for x in matches if str(x.get("symbol", "")).upper() == wanted]
    if not exact and segment.upper() == "EQ":
        exact = [x for x in matches if str(x.get("symbol", "")).upper() == wanted + "-EQ"]
    info = (exact or matches)[0]
    for key in ("symbol", "scripcode", "type"):
        if key not in info:
            raise ValueError(f"NSE symbol search response is missing {key} for {symbol}")
    return info


def _fetch_candles(session, base, info, interval, start_ts, end_ts):
    # NSE sometimes responds with HTTP 200 but an empty data list.
    # Retry the exact browser-verified request after refreshing charting cookies.
    token_text = f"{info['scripcode']}-{datetime.now(IST).strftime('%d%m%Y')}"
    token = base64.b64encode(token_text.encode("utf-8")).decode("ascii")
    chart_type, time_interval = INTERVALS[interval]
    params = {
        "token": token,
        "fromDate": int(start_ts),
        "toDate": int(end_ts) + NSE_CHART_OFFSET,
        "symbol": info["symbol"],
        "symbolType": info["type"],
        "chartType": chart_type,
        "timeInterval": time_interval,
    }

    last_error = None
    for attempt in range(1, 6):
        try:
            response = _get_with_http_fallback(
                session,
                base + "/v1/charts/symbolHistoricalData",
                params=params,
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict) and payload.get("status") is False:
                raise ValueError(
                    f"NSE chart API rejected {info['symbol']} {interval}: {payload}"
                )

            frame = _normalise_payload(
                payload, str(info["symbol"]), interval,
                start_ts=start_ts, end_ts=end_ts
            )
            if not frame.empty:
                return frame

            last_error = "NSE returned an empty candle list"
        except Exception as exc:
            last_error = str(exc)

        if attempt < 5:
            # Refresh the same browser-like session before the next attempt.
            try:
                _get_with_http_fallback(
                    session, "https://www.nseindia.com", timeout=15
                )
                home = _get_with_http_fallback(session, base + "/", timeout=15)
                home.raise_for_status()
            except Exception:
                pass
            time.sleep(min(attempt * 2, 8))

    raise RuntimeError(
        f"{info['symbol']} {interval}: no candles after 5 attempts ({last_error})"
    )

def download_intraday_historical(
    items,
    start=None,
    end=None,
    intervals=("1m", "5m", "15m", "1h"),
    segment="EQ",
    cache_path="market_data_cache.db",
    use_cache=True,
    verbose=False,
):
    """Download NSE Charting candles for intraday, daily and weekly intervals.

    Supported intervals: 1m, 5m, 15m, 1h, 1d and 1w.

    Args:
        items: One NSE symbol or a list, e.g. "INDHOTEL" or ["INDHOTEL", "RELIANCE"].
        start/end: Date or datetime strings; naive values are interpreted as IST.
                   Defaults are the previous 5 trading-calendar days through now.
        intervals: Any combination of "1m", "5m", "15m", "1h", "1d", "1w".
        segment: "AUTO" (default in download_all_timeframes), "EQ" for equities or "IDX" for indices.
        cache_path: Separate intraday tables are stored in this SQLite file.
        use_cache: Read cached candles and request only uncovered time ranges.
        verbose: Print per-symbol/interval status.

    Returns:
        DataFrame columns: symbol, interval, date, open, high, low, close, volume.
    """
    if isinstance(items, str):
        items = [items]
    items = list(dict.fromkeys(str(x).strip() for x in items if str(x).strip()))
    intervals = list(dict.fromkeys(intervals))
    invalid = [x for x in intervals if x not in INTERVALS]
    if invalid:
        raise ValueError(
            "Unsupported intervals: " + ", ".join(invalid)
            + ". Use 1m, 5m, 15m, 1h, 1d or 1w."
        )
    if not items or not intervals:
        return pd.DataFrame(columns=COLUMNS)

    now = datetime.now(IST)
    end_dt = _as_ist(end, now, end_of_day=True)
    start_dt = _as_ist(start, end_dt - timedelta(days=5))
    if start_dt >= end_dt:
        raise ValueError("start must be earlier than end")
    start_ts, end_ts = int(start_dt.timestamp()), int(end_dt.timestamp())

    session = requests.Session(impersonate="chrome120")
    session.headers.update(HEADERS)
    try:
        # Match the browser request sequence that was verified against NSE.
        _get_with_http_fallback(
            session, "https://www.nseindia.com", timeout=20
        )
        chart_home = _get_with_http_fallback(
            session, CHART_BASE + "/", timeout=20
        )
        chart_home.raise_for_status()
    except Exception as exc:
        session.close()
        raise ConnectionError(f"Could not initialise NSE charting session: {exc}") from exc
    selected_base = CHART_BASE

    con = _cache_connect(cache_path) if use_cache else None
    output = []
    pending = []
    resolved = {}
    segments = ("EQ", "IDX") if str(segment).upper() == "AUTO" else (str(segment).upper(),)

    def resolve_symbol(requested_symbol):
        last_error = None
        for current_segment in segments:
            try:
                return _fetch_symbol_info(
                    session, requested_symbol, current_segment, selected_base
                )
            except Exception as exc:
                last_error = exc
        raise RuntimeError(str(last_error))

    def download_interval(info, interval):
        actual_symbol = str(info["symbol"])
        ranges = (
            _missing_ranges(con, actual_symbol, interval, start_ts, end_ts)
            if con else [(start_ts, end_ts)]
        )
        success = True
        for range_start, range_end in ranges:
            try:
                fresh = _fetch_candles(
                    session, selected_base, info, interval, range_start, range_end
                )
                if fresh.empty:
                    raise RuntimeError("NSE returned no candles")
                output.append(fresh[COLUMNS])
                if con:
                    for row in fresh.to_dict("records"):
                        dt = _as_ist(row["date"])
                        con.execute(
                            """INSERT OR REPLACE INTO intraday_candles
                               (symbol, interval, candle_time, payload)
                               VALUES (?, ?, ?, ?)""",
                            (actual_symbol, interval, int(dt.timestamp()),
                             json.dumps(row, ensure_ascii=False)),
                        )
                    con.execute(
                        """INSERT OR IGNORE INTO intraday_coverage
                           (symbol, interval, start_time, end_time)
                           VALUES (?, ?, ?, ?)""",
                        (actual_symbol, interval, range_start, range_end),
                    )
                    con.commit()
                if verbose:
                    print(f"{actual_symbol} {interval}: downloaded {len(fresh)} candles")
            except Exception as exc:
                success = False
                if verbose:
                    print(f"{actual_symbol} {interval}: download failed: {exc}")
        return success

    try:
        # Initial pass: process every requested symbol before recovering failures.
        for requested_symbol in items:
            try:
                info = resolve_symbol(requested_symbol)
                resolved[requested_symbol] = info
            except Exception as exc:
                pending.append((requested_symbol, None))
                if verbose:
                    print(f"{requested_symbol}: symbol lookup failed: {exc}")
                continue

            for interval in intervals:
                if not download_interval(info, interval):
                    pending.append((requested_symbol, interval))

        # Automatic recovery: retry only failed lookups/timeframes.
        for recovery_round in range(1, 4):
            if not pending:
                break
            if verbose:
                print(
                    f"\\nRECOVERY ROUND {recovery_round}/3: "
                    f"retrying {len(pending)} failed requests"
                )
            time.sleep(recovery_round * 2)
            retry_queue = pending
            pending = []

            for requested_symbol, interval in retry_queue:
                info = resolved.get(requested_symbol)
                if info is None:
                    try:
                        info = resolve_symbol(requested_symbol)
                        resolved[requested_symbol] = info
                    except Exception as exc:
                        pending.append((requested_symbol, interval))
                        if verbose:
                            print(f"{requested_symbol}: lookup retry failed: {exc}")
                        continue

                    # A recovered lookup unlocks all requested intervals.
                    if interval is None:
                        for retry_interval in intervals:
                            if not download_interval(info, retry_interval):
                                pending.append((requested_symbol, retry_interval))
                        continue

                if interval is not None and not download_interval(info, interval):
                    pending.append((requested_symbol, interval))

        if verbose and pending:
            print("\\nFINAL UNRECOVERED FAILURES:")
            for requested_symbol, interval in pending:
                label = "symbol lookup" if interval is None else interval
                print(f"{requested_symbol} {label}: still failed after recovery")

        # Read cached rows once at the end; successful cached ranges are not fetched again.
        if con:
            for requested_symbol, info in resolved.items():
                actual_symbol = str(info["symbol"])
                for interval in intervals:
                    cached_rows = con.execute(
                        """SELECT payload FROM intraday_candles
                           WHERE symbol=? AND interval=? AND candle_time>=? AND candle_time<=?
                           ORDER BY candle_time""",
                        (actual_symbol, interval, start_ts, end_ts),
                    ).fetchall()
                    if cached_rows:
                        output.append(
                            pd.DataFrame([json.loads(x[0]) for x in cached_rows])[COLUMNS]
                        )
    finally:
        if con:
            con.close()
        session.close()

    if not output:
        return pd.DataFrame(columns=COLUMNS)
    result = pd.concat(output, ignore_index=True)
    result = result.drop_duplicates(subset=["symbol", "interval", "date"], keep="last")
    # Drop after-hours candles before indicators are calculated.
    result = _regular_session(result)
    # ISO date strings sort chronologically for both date-only and intraday rows.
    result = result.sort_values(["symbol", "interval", "date"])
    return result.reset_index(drop=True)


def download_all_timeframes(
    items,
    start=None,
    end=None,
    intervals=("1m", "5m", "15m", "1h", "1d", "1w"),
    segment="AUTO",
    cache_path="market_data_cache.db",
    use_cache=True,
    verbose=False,
    include_indicators=True,
    indicator_options=None,
):
    """Download all requested NSE timeframes in one call.

    Returns one DataFrame with columns:
    symbol, interval, date, open, high, low, close, volume.

    Daily and weekly rows contain date only; intraday rows contain IST time.
    The same SQLite candle cache is used for all six supported intervals.
    By default, the existing NWE and Constant Mirror indicators are calculated
    independently for every symbol and timeframe. Set include_indicators=False
    to return raw OHLCV only. indicator_options can override existing defaults.
    """
    result = download_intraday_historical(
        items=items,
        start=start,
        end=end,
        intervals=intervals,
        segment=segment,
        cache_path=cache_path,
        use_cache=use_cache,
        verbose=verbose,
    )
    if include_indicators and not result.empty:
        result = add_all_timeframe_indicators(
            result, **(indicator_options or {})
        )
    return result
