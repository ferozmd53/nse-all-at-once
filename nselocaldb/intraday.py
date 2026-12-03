"""NSE Charting API OHLCV downloader for intraday, daily and weekly candles.

All timeframes use the same endpoint and the same SQLite candle/coverage cache.
Intraday intervals use seconds; daily and weekly use chartType D/W with interval 1.
"""
from __future__ import annotations

import base64
import json
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from .indicators import add_all_timeframe_indicators
from curl_cffi import requests

IST = ZoneInfo("Asia/Kolkata")
CHART_BASE = "https://charting.nseindia.in"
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
    con.execute("""
        CREATE TABLE IF NOT EXISTS intraday_cache_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    # Rebuild legacy broad coverage from cached candle timestamps, preserving
    # all candle rows while removing false coverage beyond returned data.
    version = con.execute(
        "SELECT value FROM intraday_cache_meta WHERE key='coverage_span_v2'"
    ).fetchone()
    if not version:
        con.execute("DELETE FROM intraday_coverage")
        con.execute("""
            INSERT OR IGNORE INTO intraday_coverage
                (symbol, interval, start_time, end_time)
            SELECT symbol, interval, MIN(candle_time), MAX(candle_time)
            FROM intraday_candles GROUP BY symbol, interval
        """)
        con.execute(
            "INSERT OR REPLACE INTO intraday_cache_meta (key, value) VALUES ('coverage_span_v2', '1')"
        )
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


def _validate_ohlcv(frame):
    """Validate OHLCV rows, remove invalid candles/duplicates, and count gaps."""
    if frame is None or frame.empty:
        return pd.DataFrame(columns=COLUMNS), {
            "invalid_ohlc": 0, "duplicates": 0, "missing_gaps": 0
        }
    work = frame.copy()
    stats = {"invalid_ohlc": 0, "duplicates": 0, "missing_gaps": 0}
    required = ["open", "high", "low", "close", "volume"]
    for column in required:
        if column not in work.columns:
            work[column] = pd.NA
    values = work[required].apply(pd.to_numeric, errors="coerce")
    valid = (
        values.notna().all(axis=1)
        & values["open"].gt(0)
        & values["close"].gt(0)
        & values["high"].ge(values[["open", "low", "close"]].max(axis=1))
        & values["low"].le(values[["open", "high", "close"]].min(axis=1))
        & values["volume"].ge(0)
    )
    stats["invalid_ohlc"] = int((~valid).sum())
    work = work.loc[valid].copy()
    keys = [column for column in ("symbol", "interval", "date") if column in work.columns]
    before = len(work)
    if keys:
        work = work.drop_duplicates(subset=keys, keep="last")
    stats["duplicates"] = before - len(work)
    intraday = work[work["interval"].isin(("1m", "5m", "15m", "1h"))].copy()
    if not intraday.empty:
        intraday["_dt"] = pd.to_datetime(intraday["date"], errors="coerce")
        expected = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}
        for interval, group in intraday.dropna(subset=["_dt"]).groupby("interval"):
            for _, day_group in group.groupby(group["_dt"].dt.date):
                gaps = day_group["_dt"].sort_values().diff().dt.total_seconds().dropna()
                stats["missing_gaps"] += int((gaps > expected[interval] * 1.5).sum())
    sort_columns = [column for column in ("symbol", "interval", "date") if column in work.columns]
    work = work.sort_values(sort_columns)
    return work[COLUMNS].reset_index(drop=True), stats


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
    frame = frame.sort_values("_timestamp").drop(columns=["_timestamp"])
    return frame[COLUMNS].reset_index(drop=True)


def _fetch_symbol_info(session, symbol, segment, base):
    response = session.get(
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
        "toDate": int(end_ts),
        "symbol": info["symbol"],
        "symbolType": info["type"],
        "chartType": chart_type,
        "timeInterval": time_interval,
    }

    last_error = None
    for attempt in range(1, 6):
        try:
            response = session.get(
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
                session.get("https://www.nseindia.com", timeout=15)
                home = session.get(base + "/", timeout=15)
                home.raise_for_status()
            except Exception:
                pass
            time.sleep(min(attempt * 2, 8))

    raise RuntimeError(
        f"{info['symbol']} {interval}: no candles after 5 attempts ({last_error})"
    )

class _DownloadProgress:
    """Show a Tkinter progress dashboard that works alongside Python IDLE."""

    def __init__(self, total):
        self.total = total
        self.completed = 0
        self.candles = 0
        self.failures = 0
        self.current = "Starting"
        self.started = time.monotonic()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._success = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._root = None
        self._window_closed = False

    def start(self):
        # Print exactly once in IDLE or CMD; live updates stay in the dashboard.
        print(
            "NSE DATA DOWNLOADER STARTED - LIVE PROGRESS IN SEPARATE WINDOW",
            flush=True,
        )
        self._thread.start()
        # Let the dashboard open before the downloader starts its first request.
        self._ready.wait(timeout=3)

    def update(self, current=None, completed=0, candles=0, failures=0):
        with self._lock:
            if current is not None:
                self.current = str(current)
            self.completed += completed
            self.candles += candles
            self.failures += failures

    def _snapshot(self):
        with self._lock:
            return self.completed, self.candles, self.failures, self.current

    def _run(self):
        try:
            import tkinter as tk
            from tkinter import ttk

            root = tk.Tk()
            self._root = root
            root.title("NSE DATA DOWNLOADER")
            root.geometry("520x330")
            root.minsize(460, 300)
            root.configure(bg="#101820")
            root.protocol("WM_DELETE_WINDOW", self._close_window)

            outer = tk.Frame(root, bg="#101820", padx=24, pady=20)
            outer.pack(fill="both", expand=True)

            tk.Label(
                outer, text="NSE DATA DOWNLOADER",
                font=("Segoe UI", 15, "bold"),
                fg="#FFFFFF", bg="#101820"
            ).pack(anchor="w")

            self._status_label = tk.Label(
                outer, text="RUNNING",
                font=("Segoe UI", 9, "bold"),
                fg="#55D6A7", bg="#101820"
            )
            self._status_label.pack(anchor="w", pady=(8, 0))

            self._clock_label = tk.Label(
                outer, text="00:00:00",
                font=("Segoe UI", 30, "bold"),
                fg="#FFFFFF", bg="#101820"
            )
            self._clock_label.pack(anchor="w", pady=(2, 0))

            tk.Label(
                outer, text="ELAPSED TIME",
                font=("Segoe UI", 8),
                fg="#9AA8B5", bg="#101820"
            ).pack(anchor="w")

            style = ttk.Style(root)
            style.theme_use("clam")
            style.configure(
                "NSE.Horizontal.TProgressbar",
                troughcolor="#263442",
                background="#35B88A",
                bordercolor="#263442",
                lightcolor="#35B88A",
                darkcolor="#35B88A",
                thickness=13,
            )
            self._bar = ttk.Progressbar(
                outer, maximum=max(self.total, 1),
                style="NSE.Horizontal.TProgressbar"
            )
            self._bar.pack(fill="x", pady=(18, 5))

            self._percent_label = tk.Label(
                outer, text=f"0% completed  |  0 / {self.total} tasks",
                font=("Segoe UI", 10, "bold"),
                fg="#FFFFFF", bg="#101820"
            )
            self._percent_label.pack(anchor="w", pady=(0, 14))

            self._current_label = tk.Label(
                outer, text="Currently processing: Starting",
                font=("Segoe UI", 10),
                fg="#DCE5EC", bg="#101820", anchor="w"
            )
            self._current_label.pack(anchor="w", pady=3)

            self._candles_label = tk.Label(
                outer, text="Candles downloaded: 0",
                font=("Segoe UI", 10),
                fg="#DCE5EC", bg="#101820", anchor="w"
            )
            self._candles_label.pack(anchor="w", pady=3)

            self._errors_label = tk.Label(
                outer, text="Errors: 0",
                font=("Segoe UI", 10),
                fg="#DCE5EC", bg="#101820", anchor="w"
            )
            self._errors_label.pack(anchor="w", pady=3)

            self._ready.set()
            self._refresh()
            root.mainloop()
        except Exception as exc:
            # Keep downloading even if Tk is unavailable (for example, on a
            # headless machine). The final status is still reported by caller.
            self._gui_error = str(exc)
            self._ready.set()

    def _refresh(self):
        if self._window_closed or self._root is None:
            return

        completed, candles, failures, current = self._snapshot()
        elapsed = int(time.monotonic() - self.started)
        clock = f"{elapsed // 3600:02d}:{(elapsed % 3600) // 60:02d}:{elapsed % 60:02d}"
        percent = int(completed * 100 / self.total) if self.total else 100

        self._clock_label.configure(text=clock)
        self._bar["value"] = min(completed, self.total)
        self._percent_label.configure(
            text=f"{percent}% completed  |  {completed} / {self.total} tasks"
        )
        self._current_label.configure(text=f"Currently processing: {current}")
        self._candles_label.configure(text=f"Candles downloaded: {candles:,}")
        self._errors_label.configure(text=f"Errors: {failures}")

        if self._stop.is_set():
            self._status_label.configure(
                text="COMPLETED" if self._success else "STOPPED",
                fg="#55D6A7" if self._success else "#FFB86B",
            )
            self._current_label.configure(
                text="Download finished" if self._success else "Download stopped"
            )
            self._root.after(1800, self._destroy_window)
        else:
            self._root.after(250, self._refresh)

    def _close_window(self):
        # Closing the dashboard does not cancel the data download.
        self._window_closed = True
        self._destroy_window()

    def _destroy_window(self):
        if self._root is not None:
            try:
                self._root.destroy()
            except Exception:
                pass
            self._root = None

    def finish(self, success=True):
        self._success = success
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)


def download_intraday_historical(
    items,
    start=None,
    end=None,
    intervals=("1m", "5m", "15m", "1h"),
    segment="EQ",
    cache_path="nse_history_cache.sqlite3",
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
        verbose: Print one startup message and show a separate live-updating progress dashboard.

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
        session.get("https://www.nseindia.com", timeout=20)
        chart_home = session.get(CHART_BASE + "/", timeout=20)
        chart_home.raise_for_status()
    except Exception as exc:
        session.close()
        raise ConnectionError(f"Could not initialise NSE charting session: {exc}") from exc
    selected_base = CHART_BASE

    con = _cache_connect(cache_path) if use_cache else None
    output = []
    progress = _DownloadProgress(len(items) * len(intervals)) if verbose else None
    if progress:
        progress.start()
    completed_normally = False
    try:
        for requested_symbol in items:
            if progress:
                progress.update(current=f"{requested_symbol} symbol lookup")
            info = None
            lookup_error = None
            segments = ("EQ", "IDX") if str(segment).upper() == "AUTO" else (str(segment).upper(),)
            for current_segment in segments:
                try:
                    info = _fetch_symbol_info(
                        session, requested_symbol, current_segment, selected_base
                    )
                    break
                except Exception as exc:
                    lookup_error = exc
            if info is None:
                if progress:
                    progress.update(
                        current=f"{requested_symbol} lookup failed",
                        completed=len(intervals),
                        failures=len(intervals),
                    )
                continue
            actual_symbol = str(info["symbol"])

            for interval in intervals:
                if progress:
                    progress.update(current=f"{actual_symbol} {interval}")
                interval_failed = False
                frames = []
                ranges = _missing_ranges(con, actual_symbol, interval, start_ts, end_ts) if con else [(start_ts, end_ts)]
                for range_start, range_end in ranges:
                    try:
                        fresh = _fetch_candles(
                            session, selected_base, info, interval, range_start, range_end
                        )
                        if not fresh.empty:
                            frames.append(fresh)
                            fresh, validation = _validate_ohlcv(fresh)
                            if verbose and any(validation.values()):
                                print(
                                    f"{actual_symbol} {interval} validation | "
                                    f"invalid OHLC: {validation['invalid_ohlc']} | "
                                    f"duplicates: {validation['duplicates']} | "
                                    f"missing intraday gaps: {validation['missing_gaps']}"
                                )
                            if fresh.empty:
                                continue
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
                                actual_start = min(
                                    int(_as_ist(row["date"]).timestamp())
                                    for row in fresh.to_dict("records")
                                )
                                actual_end = max(
                                    int(_as_ist(row["date"]).timestamp())
                                    for row in fresh.to_dict("records")
                                )
                                # Record observed candle boundaries only.
                                con.execute(
                                    """INSERT OR IGNORE INTO intraday_coverage
                                       (symbol, interval, start_time, end_time)
                                       VALUES (?, ?, ?, ?)""",
                                    (actual_symbol, interval, actual_start, actual_end),
                                )
                                con.commit()
                    except Exception:
                        interval_failed = True

                if con:
                    cached_rows = con.execute(
                        """SELECT payload FROM intraday_candles
                           WHERE symbol=? AND interval=? AND candle_time>=? AND candle_time<=?
                           ORDER BY candle_time""",
                        (actual_symbol, interval, start_ts, end_ts),
                    ).fetchall()
                    if cached_rows:
                        frames.append(pd.DataFrame([json.loads(x[0]) for x in cached_rows]))
                candle_count = 0
                if frames:
                    merged = pd.concat(frames, ignore_index=True)
                    merged = merged.drop_duplicates(subset=["symbol", "interval", "date"], keep="last")
                    output.append(merged[COLUMNS])
                    candle_count = len(merged)
                if progress:
                    progress.update(
                        current=f"{actual_symbol} {interval}",
                        completed=1,
                        candles=candle_count,
                        failures=int(interval_failed),
                    )
        completed_normally = True
    finally:
        if con:
            con.close()
        session.close()
        if progress:
            progress.finish(success=completed_normally)

    if not output:
        return pd.DataFrame(columns=COLUMNS)
    result = pd.concat(output, ignore_index=True)
    result, validation = _validate_ohlcv(result)
    if verbose and any(validation.values()):
        print(
            "FINAL DATA VALIDATION | "
            f"invalid OHLC: {validation['invalid_ohlc']} | "
            f"duplicates: {validation['duplicates']} | "
            f"missing intraday gaps: {validation['missing_gaps']}"
        )
    # ISO date strings sort chronologically for both date-only and intraday rows.
    result = result.sort_values(["symbol", "interval", "date"])
    return result.reset_index(drop=True)


def download_all_timeframes(
    items,
    start=None,
    end=None,
    intervals=("1m", "5m", "15m", "1h", "1d", "1w"),
    segment="AUTO",
    cache_path="nse_history_cache.sqlite3",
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
