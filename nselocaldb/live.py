"""SQLite-backed live NSE candles and indicators for 1m/5m/15m/1h/daily.

The live updater polls the already verified NSE charting historical-candle
endpoint for the latest 1-minute candles, then builds the other timeframes
locally. SQLite is the shared persistent store; the existing historical
download/cache modules are not modified.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
from curl_cffi import requests

from .intraday import (
    CHART_BASE, HEADERS, IST, _normalise_payload, _fetch_symbol_info,
)
from .indicators import add_daily_indicators

LIVE_INTERVALS = ("1m", "5m", "15m", "1h", "1d")
OHLCV = ["symbol", "interval", "date", "open", "high", "low", "close", "volume"]


def _connect(path):
    con = sqlite3.connect(path, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA busy_timeout=30000")
    con.execute("""
        CREATE TABLE IF NOT EXISTS live_candles (
            symbol TEXT NOT NULL,
            interval TEXT NOT NULL,
            candle_time INTEGER NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(symbol, interval, candle_time)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS live_indicators (
            symbol TEXT NOT NULL,
            interval TEXT NOT NULL,
            candle_time INTEGER NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY(symbol, interval, candle_time)
        )
    """)
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_live_candles_lookup "
        "ON live_candles(symbol, interval, candle_time)"
    )
    con.commit()
    return con


def _stamp(value):
    dt = pd.to_datetime(value, errors="coerce")
    if pd.isna(dt):
        return None
    py = dt.to_pydatetime()
    if py.tzinfo is None:
        py = py.replace(tzinfo=IST)
    else:
        py = py.astimezone(IST)
    return int(py.timestamp())


def _store_frame(con, frame, interval):
    if frame is None or frame.empty:
        return 0
    rows = []
    for record in frame.to_dict("records"):
        stamp = _stamp(record.get("date"))
        if stamp is None:
            continue
        item = {
            "symbol": str(record.get("symbol", "")),
            "interval": interval,
            "date": pd.to_datetime(record["date"]).strftime("%Y-%m-%d %H:%M:%S"),
            "open": float(record["open"]),
            "high": float(record["high"]),
            "low": float(record["low"]),
            "close": float(record["close"]),
            "volume": int(float(record.get("volume", 0) or 0)),
        }
        rows.append((
            item["symbol"], interval, stamp,
            json.dumps(item, ensure_ascii=False, default=str),
        ))
    if rows:
        con.executemany(
            """INSERT OR REPLACE INTO live_candles
               (symbol, interval, candle_time, payload) VALUES (?, ?, ?, ?)""",
            rows,
        )
        con.commit()
    return len(rows)


def _sync_existing_history(con, symbols):
    """Copy existing daily and intraday SQLite caches into the unified live store."""
    for symbol in symbols:
        try:
            rows = con.execute(
                "SELECT candle_time, payload FROM intraday_candles WHERE symbol=?",
                (symbol,),
            ).fetchall()
            for stamp, payload in rows:
                record = json.loads(payload)
                interval = record.get("interval")
                if interval in LIVE_INTERVALS:
                    con.execute(
                        """INSERT OR IGNORE INTO live_candles
                           (symbol, interval, candle_time, payload) VALUES (?, ?, ?, ?)""",
                        (symbol, interval, int(stamp), payload),
                    )
        except sqlite3.OperationalError:
            pass

        try:
            rows = con.execute(
                "SELECT candle_date, payload FROM candles WHERE item=?",
                (symbol,),
            ).fetchall()
            for candle_date, payload in rows:
                record = json.loads(payload)
                record["symbol"] = symbol
                record["interval"] = "1d"
                record["date"] = str(record.get("date", candle_date))
                stamp = _stamp(record["date"])
                if stamp is not None:
                    con.execute(
                        """INSERT OR IGNORE INTO live_candles
                           (symbol, interval, candle_time, payload) VALUES (?, '1d', ?, ?)""",
                        (symbol, stamp, json.dumps(record, default=str, ensure_ascii=False)),
                    )
        except sqlite3.OperationalError:
            pass
    con.commit()


def _read_frame(con, symbol, interval, limit=None, start_ts=None):
    sql = """SELECT payload FROM live_candles
             WHERE symbol=? AND interval=?"""
    args = [symbol, interval]
    if start_ts is not None:
        sql += " AND candle_time>=?"
        args.append(int(start_ts))
    sql += " ORDER BY candle_time"
    if limit:
        sql = """SELECT payload FROM (
                   SELECT payload, candle_time FROM live_candles
                   WHERE symbol=? AND interval=? ORDER BY candle_time DESC LIMIT ?
                 ) ORDER BY candle_time"""
        args.append(int(limit))
    rows = con.execute(sql, args).fetchall()
    if not rows:
        return pd.DataFrame(columns=OHLCV)
    return pd.DataFrame([json.loads(row[0]) for row in rows])


def _aggregation_start(timestamp, interval):
    """Return the active NSE aggregation bucket start in IST."""
    dt = datetime.fromtimestamp(int(timestamp), tz=IST)
    if interval == "1d":
        bucket = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    elif interval == "1h":
        minutes_from_open = dt.hour * 60 + dt.minute - (9 * 60 + 15)
        bucket_minute = (9 * 60 + 15) + (minutes_from_open // 60) * 60
        hour, minute = divmod(bucket_minute, 60)
        bucket = dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
    else:
        minutes = 5 if interval == "5m" else 15
        bucket = dt.replace(
            minute=(dt.minute // minutes) * minutes,
            second=0,
            microsecond=0,
        )
    return int(bucket.timestamp())


def _aggregate_minutes(one_minute, interval):
    if one_minute.empty:
        return pd.DataFrame(columns=OHLCV)
    data = one_minute.copy()
    data["date"] = pd.to_datetime(data["date"], errors="coerce")
    data = data.dropna(subset=["date"]).sort_values("date")
    data = data.set_index("date")
    if interval == "1m":
        return data.reset_index()[OHLCV]
    rule = {"5m": "5min", "15m": "15min", "1h": "60min", "1d": "1D"}[interval]
    offset = "9h15min"
    grouped = data.resample(
        rule, origin="start_day", offset=offset, label="left", closed="left"
    ).agg({
        "symbol": "last",
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    })
    grouped = grouped.dropna(subset=["open", "high", "low", "close"])
    if interval == "1d":
        grouped.index = grouped.index.normalize()
    grouped["interval"] = interval
    grouped = grouped.reset_index().rename(columns={"index": "date"})
    grouped["date"] = grouped["date"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return grouped[OHLCV].reset_index(drop=True)


def _refresh_indicators(con, symbol, interval):
    latest_row = con.execute(
        """SELECT candle_time, payload FROM live_candles
           WHERE symbol=? AND interval=?
           ORDER BY candle_time DESC LIMIT 1""",
        (symbol, interval),
    ).fetchone()
    if latest_row is None:
        return None
    saved_row = con.execute(
        """SELECT payload FROM live_indicators
           WHERE symbol=? AND interval=?
           ORDER BY candle_time DESC LIMIT 1""",
        (symbol, interval),
    ).fetchone()
    if saved_row:
        latest_candle = json.loads(latest_row[1])
        saved_indicator = json.loads(saved_row[0])
        fields = ("date", "open", "high", "low", "close", "volume")
        if all(latest_candle.get(key) == saved_indicator.get(key) for key in fields):
            return saved_indicator
    frame = _read_frame(con, symbol, interval)
    if frame.empty or len(frame) < 3:
        return None
    frame = frame.sort_values("date").reset_index(drop=True)
    calculated = add_daily_indicators(frame)
    latest = calculated.iloc[-1].to_dict()
    stamp = _stamp(latest.get("date"))
    if stamp is None:
        return latest
    con.execute(
        """INSERT OR REPLACE INTO live_indicators
           (symbol, interval, candle_time, payload) VALUES (?, ?, ?, ?)""",
        (symbol, interval, stamp, json.dumps(latest, default=str, ensure_ascii=False)),
    )
    con.commit()
    return latest


def get_live_data(items=None, intervals=LIVE_INTERVALS, limit=500,
                  cache_path="nse_history_cache.sqlite3"):
    """Read the newest stored OHLCV candles from SQLite without network access."""
    symbols = [items] if isinstance(items, str) else list(items or [])
    con = _connect(cache_path)
    try:
        result = []
        query_symbols = symbols or [
            row[0] for row in con.execute("SELECT DISTINCT symbol FROM live_candles")
        ]
        for symbol in query_symbols:
            for interval in intervals:
                frame = _read_frame(con, symbol, interval, limit=limit)
                if not frame.empty:
                    result.append(frame)
        return pd.concat(result, ignore_index=True) if result else pd.DataFrame(columns=OHLCV)
    finally:
        con.close()


def get_live_indicators(items=None, intervals=LIVE_INTERVALS, limit=1,
                        cache_path="nse_history_cache.sqlite3"):
    """Read the latest stored indicator rows from SQLite without network access."""
    symbols = [items] if isinstance(items, str) else list(items or [])
    con = _connect(cache_path)
    try:
        query_symbols = symbols or [
            row[0] for row in con.execute("SELECT DISTINCT symbol FROM live_indicators")
        ]
        result = []
        for symbol in query_symbols:
            for interval in intervals:
                rows = con.execute(
                    """SELECT payload FROM live_indicators
                       WHERE symbol=? AND interval=?
                       ORDER BY candle_time DESC LIMIT ?""",
                    (symbol, interval, int(limit)),
                ).fetchall()
                result.extend(json.loads(row[0]) for row in reversed(rows))
        return pd.DataFrame(result)
    finally:
        con.close()



def _fetch_live_candles(session, info, start_ts, end_ts):
    """Fetch only the requested recent time range (not the full NSE history)."""
    token_text = f"{info['scripcode']}-{datetime.now(IST).strftime('%d%m%Y')}"
    token = base64.b64encode(token_text.encode("utf-8")).decode("ascii")
    params = {
        "token": token,
        "fromDate": int(start_ts),
        "toDate": int(end_ts),
        "symbol": info["symbol"],
        "symbolType": info["type"],
        "chartType": "I",
        "timeInterval": 60,
    }
    last_error = None
    for attempt in range(1, 4):
        try:
            response = session.get(
                CHART_BASE + "/v1/charts/symbolHistoricalData",
                params=params,
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, dict) and payload.get("status") is False:
                raise ValueError(f"NSE rejected live request: {payload}")
            frame = _normalise_payload(
                payload, str(info["symbol"]), "1m",
                start_ts=start_ts, end_ts=end_ts,
            )
            if not frame.empty:
                return frame
            last_error = "NSE returned no candles for the requested range"
        except Exception as exc:
            last_error = str(exc)
        if attempt < 3:
            time.sleep(attempt)
    raise RuntimeError(f"{info['symbol']} live fetch failed: {last_error}")


def run_live(items, poll_seconds=5, history_days=5,
             intervals=LIVE_INTERVALS, cache_path="nse_history_cache.sqlite3",
             segment="EQ", stop_event=None, verbose=True):
    """Poll NSE's verified 1-minute chart endpoint and persist live candles.

    1m is fetched from NSE. 5m/15m/1h and daily candles are aggregated locally
    from 1m candles. Existing cached historical candles are copied into the
    same SQLite live tables for indicator warm-up. Press Ctrl+C to stop.
    """
    if isinstance(items, str):
        items = [items]
    symbols = list(dict.fromkeys(str(x).strip() for x in items if str(x).strip()))
    if not symbols:
        raise ValueError("Provide at least one NSE symbol")
    bad = set(intervals) - set(LIVE_INTERVALS)
    if bad:
        raise ValueError("Unsupported intervals: " + ", ".join(sorted(bad)))
    poll_seconds = max(2, float(poll_seconds))
    stop_event = stop_event or threading.Event()

    session = requests.Session(impersonate="chrome120")
    session.headers.update(HEADERS)
    try:
        session.get("https://www.nseindia.com", timeout=20)
        home = session.get(CHART_BASE + "/", timeout=20)
        home.raise_for_status()
        infos = {}
        for symbol in symbols:
            infos[symbol] = _fetch_symbol_info(session, symbol, segment, CHART_BASE)

        con = _connect(cache_path)
        try:
            _sync_existing_history(con, [str(x["symbol"]) for x in infos.values()])
            if verbose:
                print("LIVE STARTED | SQLite:", cache_path,
                      "| symbols:", ", ".join(symbols),
                      "| intervals:", ", ".join(intervals))

            while not stop_event.is_set():
                cycle_start = time.monotonic()
                for requested in symbols:
                    info = infos[requested]
                    actual = str(info["symbol"])
                    now = datetime.now(IST)
                    end_ts = int(now.timestamp())
                    previous = con.execute(
                        """SELECT MAX(candle_time) FROM live_candles
                           WHERE symbol=? AND interval='1m'""",
                        (actual,),
                    ).fetchone()[0]
                    # First run gets a small warm-up window. Later polls request
                    # only the last saved candle onward, with a 2-minute overlap
                    # so the still-forming candle can be refreshed.
                    start_ts = (
                        max(0, int(previous) - 120)
                        if previous is not None
                        else int((now - timedelta(days=history_days)).timestamp())
                    )
                    try:
                        one_minute = _fetch_live_candles(
                            session, info, start_ts, end_ts
                        )
                        if one_minute.empty:
                            if verbose:
                                print(actual, "no latest 1m candles returned")
                            continue

                        one_minute, validation = _validate_ohlcv(one_minute)
                        if verbose and any(validation.values()):
                            print(
                                f"{actual} 1m validation | "
                                f"invalid OHLC: {validation['invalid_ohlc']} | "
                                f"duplicates: {validation['duplicates']} | "
                                f"missing gaps: {validation['missing_gaps']}"
                            )
                        if one_minute.empty:
                            continue
                        _store_frame(con, one_minute, "1m")
                        first_stamp = min(_stamp(value) for value in one_minute["date"])
                        for interval in intervals:
                            if interval == "1m":
                                continue
                            bucket_start = _aggregation_start(first_stamp, interval)
                            # Read only from the active bucket, not the complete
                            # multi-year 1m table, on every polling cycle.
                            base = _read_frame(
                                con, actual, "1m", start_ts=bucket_start
                            )
                            aggregated = _aggregate_minutes(base, interval)
                            _store_frame(con, aggregated, interval)

                        latest = {}
                        for interval in intervals:
                            latest[interval] = _refresh_indicators(con, actual, interval)

                        if verbose:
                            latest_1m = one_minute.iloc[-1]
                            print(
                                f"{actual} | {latest_1m['date']} | "
                                f"O:{latest_1m['open']} H:{latest_1m['high']} "
                                f"L:{latest_1m['low']} C:{latest_1m['close']} "
                                f"V:{latest_1m['volume']} | SQLite updated"
                            )
                    except Exception as exc:
                        if verbose:
                            print(f"{actual}: live update error: {exc}")

                elapsed = time.monotonic() - cycle_start
                stop_event.wait(max(0.1, poll_seconds - elapsed))
        finally:
            con.close()
    finally:
        session.close()
