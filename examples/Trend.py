import numpy as np
import pandas as pd
from tvDatafeed import TvDatafeed, Interval
from datetime import datetime, timedelta
import sqlite3
import xlwings as xw
import os
import time
import sys
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── Settings ──────────────────────────────────────────────────────────────────
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)

EXCHANGE = "NSE"
INTERVAL = Interval.in_daily
MAX_BARS = 5000
ATR_PERIOD = 200
MAX_WORKERS = 5  # Parallel workers

# ── Parameters ────────────────────────────────────────────────────────────────
flipMult = 2.86
maxStepAtr = -0.034
bandMult = 2.02
holdBars = 0

# ── Excel Setup ──────────────────────────────────────────────────────────────
EXCEL_FILE = 'PythonTrader_Terminal_LMT.xlsm'
excel_name = None
symbol_tokens = set()
processed_count = 0

# ── SQLite Cache ─────────────────────────────────────────────────────────────
DB_PATH = "market_data.db"

def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS market_data (
                symbol TEXT,
                date TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL,
                PRIMARY KEY (symbol, date)
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS cache_meta (
                symbol TEXT PRIMARY KEY,
                last_updated TEXT,
                total_bars INTEGER
            )
        ''')
        conn.commit()

# ── Symbol Formatting ────────────────────────────────────────────────────────
def format_symbol(symbol):
    """
    Format symbol for TradingView compatibility
    Converts: NAM-INDIA -> NAM_INDIA, BAJAJ-AUTO -> BAJAJ_AUTO
              GVT&D -> GVT_D, M&M -> M_M
    """
    if not symbol:
        return symbol
    
    # Convert to string and uppercase
    symbol = str(symbol).strip().upper()
    
    # Replace common special characters
    symbol = symbol.replace('-', '_')   # NAM-INDIA -> NAM_INDIA
    symbol = symbol.replace('.', '_')   # HDFC.BANK -> HDFC_BANK
    symbol = symbol.replace('/', '_')   # RELIANCE/INFRA -> RELIANCE_INFRA
    symbol = symbol.replace(' ', '_')   # HDFC BANK -> HDFC_BANK
    symbol = symbol.replace('&', '_')   # GVT&D -> GVT_D, M&M -> M_M
    symbol = symbol.replace('*', '_')   # ABC*DEF -> ABC_DEF
    symbol = symbol.replace('+', '_')   # ABC+DEF -> ABC_DEF
    symbol = symbol.replace('@', '_')   # ABC@DEF -> ABC_DEF
    symbol = symbol.replace('#', '_')   # ABC#DEF -> ABC_DEF
    
    # Remove any remaining special characters except underscore and alphanumeric
    symbol = re.sub(r'[^A-Z0-9_]', '', symbol)
    
    # Remove consecutive underscores
    symbol = re.sub(r'_+', '_', symbol)
    
    # Remove leading/trailing underscores
    symbol = symbol.strip('_')
    
    return symbol

# ── Retry Decorator (Original style with faster delays) ────────────────────
def retry_on_failure(max_retries=3, delay=0.5, backoff=1.5):
    """Decorator to retry function on failure with exponential backoff"""
    def decorator(func):
        def wrapper(*args, **kwargs):
            retries = 0
            current_delay = delay
            
            while retries < max_retries:
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    retries += 1
                    error_msg = str(e)
                    
                    if "Connection to remote host was lost" in error_msg or "remote host" in error_msg.lower():
                        print(f"    ⚠️ Connection lost (attempt {retries}/{max_retries})")
                    elif "timeout" in error_msg.lower():
                        print(f"    ⚠️ Timeout (attempt {retries}/{max_retries})")
                    elif "no data" in error_msg.lower():
                        print(f"    ⚠️ No data (attempt {retries}/{max_retries})")
                    elif "429" in error_msg or "Too Many Requests" in error_msg:
                        print(f"    ⚠️ Rate limited (attempt {retries}/{max_retries})")
                        current_delay = 2.0 * retries  # Longer wait for rate limiting
                    else:
                        print(f"    ⚠️ Error (attempt {retries}/{max_retries}): {error_msg[:50]}")
                    
                    if retries >= max_retries:
                        print(f"    ❌ Failed after {max_retries} attempts")
                        raise
                    
                    print(f"    🔄 Retrying in {current_delay:.1f} seconds...")
                    time.sleep(current_delay)
                    current_delay *= backoff
                    
                    if "excel" in func.__name__.lower() or "sheet" in func.__name__.lower():
                        global excel_name
                        excel_name = None
            
            return None
        return wrapper
    return decorator

# ── Excel Functions ──────────────────────────────────────────────────────────
def get_excel_app():
    global excel_name
    try:
        if excel_name is None:
            try:
                excel_name = xw.Book(EXCEL_FILE)
                print(f"✅ Connected to Excel: {EXCEL_FILE}")
            except Exception as e:
                print(f"Could not open workbook, creating new instance...")
                app = xw.App(visible=True, add_book=False)
                excel_name = app.books.open(EXCEL_FILE)
        return excel_name
    except Exception as e:
        print(f"❌ Excel error: {e}")
        return None

@retry_on_failure(max_retries=3, delay=0.5, backoff=1.5)
def get_symbols_from_excel():
    global excel_name
    
    if excel_name is None:
        excel_name = get_excel_app()
        if excel_name is None:
            return []
    
    try:
        try:
            dt_sheet = excel_name.sheets("preopen ")
        except:
            try:
                dt_sheet = excel_name.sheets("preopen")
            except:
                print("❌ Sheet 'preopen ' not found")
                return []
        
        symbols = dt_sheet.range("A2:A211").value
        
        if not symbols:
            return []
        
        current = []
        for s in symbols:
            if s and str(s).strip():
                clean = str(s).strip().upper()
                if clean and clean != 'NONE' and clean != 'NULL' and len(clean) > 1:
                    formatted = format_symbol(clean)
                    current.append(formatted)
        
        return current
        
    except Exception as e:
        raise Exception(f"Excel read error: {e}")

# ── Indicator Calculations ──────────────────────────────────────────────────
def calculate_indicators(df):
    df = df.copy()
    df['date'] = df.index.strftime('%Y-%m-%d')
    
    high = df["high"].values.astype(np.float64)
    low = df["low"].values.astype(np.float64)
    close = df["close"].values.astype(np.float64)
    n = len(df)
    
    # ATR - Vectorized
    tr = np.maximum(high - low, np.maximum(np.abs(high - np.roll(close, 1)), np.abs(low - np.roll(close, 1))))
    tr[0] = high[0] - low[0]
    
    atr = np.full(n, np.nan)
    atr[ATR_PERIOD - 1] = np.mean(tr[:ATR_PERIOD])
    for i in range(ATR_PERIOD, n):
        atr[i] = (atr[i-1] * (ATR_PERIOD - 1) + tr[i]) / ATR_PERIOD
    
    # Trend
    trend = np.full(n, np.nan)
    direction = np.zeros(n, dtype=int)
    bars_in = np.zeros(n, dtype=int)
    ext = np.zeros(n, dtype=int)
    
    for i in range(n):
        a = atr[i]
        if i == 0 or np.isnan(trend[i-1]) or np.isnan(a):
            trend[i] = close[i]
            continue
        
        prev_trend = trend[i-1]
        prev_dir = direction[i-1]
        prev_bars = bars_in[i-1]
        prev_ext = ext[i-1]
        
        stepBase = a * 2.52
        maxStep = a * maxStepAtr
        trigger = a * flipMult
        stepSize = min(stepBase + 0.0093 * prev_bars * a, maxStep)
        
        startLong = close[i] > prev_trend + trigger
        startShort = close[i] < prev_trend - trigger
        flip = (startLong or startShort) and prev_bars >= 0
        
        if flip and prev_ext <= 0:
            trend[i] = close[i]
            direction[i] = 1 if startLong else -1
            bars_in[i] = 1
            ext[i] = holdBars
        else:
            trend[i] = prev_trend + stepSize if prev_dir == 1 else prev_trend - stepSize if prev_dir == -1 else prev_trend
            direction[i] = prev_dir
            bars_in[i] = prev_bars + 1
            ext[i] = max(prev_ext - 1, 0)
    
    df["trend"] = trend.round(2)
    df["upper"] = (trend + atr * bandMult).round(2)
    df["lower"] = (trend - atr * bandMult).round(2)
    df["atr"] = atr.round(4)
    df["direction"] = direction
    df["trend_direction"] = df["direction"].map({1: "UP", -1: "DOWN", 0: "NEUTRAL"})
    
    return df

def generate_signals(df):
    df = df.copy()
    conditions = [
        (df['close'] < df['lower']) & (df['trend_direction'] == 'UP'),
        (df['close'] < df['trend']) & (df['trend_direction'] == 'UP'),
        (df['close'] > df['upper']) & (df['trend_direction'] == 'DOWN'),
        (df['close'] > df['trend']) & (df['trend_direction'] == 'DOWN')
    ]
    choices = ['STRONG BUY', 'BUY', 'STRONG SELL', 'SELL']
    df['signal'] = np.select(conditions, choices, default='HOLD')
    
    df['position'] = np.select(
        [df['close'] > df['upper'], df['close'] < df['lower'], df['close'] > df['trend'], df['close'] < df['trend']],
        ['out_sell', 'out_buy', 'Bullish', 'Bearish'],
        default='Neutral'
    )
    
    return df

# ── Band Analysis ──────────────────────────────────────────────────────────
def calculate_band_analysis(df):
    df = df.copy()
    lookback = 20
    
    n = len(df)
    days_open_above_upper = np.zeros(n, dtype=int)
    days_open_below_lower = np.zeros(n, dtype=int)
    days_close_above_upper = np.zeros(n, dtype=int)
    days_close_below_lower = np.zeros(n, dtype=int)
    
    for i in range(lookback, n):
        start_idx = i - lookback
        days_open_above_upper[i] = np.sum(df['open'].iloc[start_idx:i] > df['upper'].iloc[start_idx:i])
        days_open_below_lower[i] = np.sum(df['open'].iloc[start_idx:i] < df['lower'].iloc[start_idx:i])
        days_close_above_upper[i] = np.sum(df['close'].iloc[start_idx:i] > df['upper'].iloc[start_idx:i])
        days_close_below_lower[i] = np.sum(df['close'].iloc[start_idx:i] < df['lower'].iloc[start_idx:i])
    
    df['days_above_upper'] = days_open_above_upper + days_close_above_upper
    df['days_below_lower'] = days_open_below_lower + days_close_below_lower
    df['days_open_above_upper'] = days_open_above_upper
    df['days_open_below_lower'] = days_open_below_lower
    df['days_close_above_upper'] = days_close_above_upper
    df['days_close_below_lower'] = days_close_below_lower
    
    return df

def calculate_streak(df):
    df = df.copy()
    
    close_above_upper = (df['close'] > df['upper']).astype(int)
    close_below_lower = (df['close'] < df['lower']).astype(int)
    
    streak_above = close_above_upper * (close_above_upper.groupby(
        (close_above_upper != close_above_upper.shift()).cumsum()
    ).cumcount() + 1)
    df['streak_above_upper'] = streak_above.fillna(0).astype(int)
    
    streak_below = close_below_lower * (close_below_lower.groupby(
        (close_below_lower != close_below_lower.shift()).cumsum()
    ).cumcount() + 1)
    df['streak_below_lower'] = streak_below.fillna(0).astype(int)
    
    return df

def get_band_status(row):
    close = row['close']
    open_price = row['open']
    upper = row['upper']
    lower = row['lower']
    
    if close > upper and open_price > upper:
        return "BOTH_ABOVE_UPPER"
    elif close < lower and open_price < lower:
        return "BOTH_BELOW_LOWER"
    elif close > upper:
        return "CLOSE_ABOVE_UPPER"
    elif open_price > upper:
        return "OPEN_ABOVE_UPPER"
    elif close < lower:
        return "CLOSE_BELOW_LOWER"
    elif open_price < lower:
        return "OPEN_BELOW_LOWER"
    else:
        return "WITHIN_BANDS"

# ── Data Download with Retry ─────────────────────────────────────────────────
@retry_on_failure(max_retries=3, delay=0.5, backoff=1.5)
def download_data(symbol):
    tv = TvDatafeed()
    df = tv.get_hist(symbol=symbol, exchange=EXCHANGE, interval=INTERVAL, n_bars=MAX_BARS)
    if df is None:
        raise Exception(f"No data received for {symbol}")
    return df

def get_cached_data(symbol):
    init_db()
    
    with sqlite3.connect(DB_PATH) as conn:
        meta = conn.execute(
            'SELECT last_updated FROM cache_meta WHERE symbol = ?', 
            (symbol,)
        ).fetchone()
        
        if meta:
            last_updated = datetime.fromisoformat(meta[0])
            age = (datetime.now() - last_updated).days
            if age < 1:
                df = pd.read_sql_query(
                    'SELECT date, open, high, low, close, volume FROM market_data WHERE symbol = ? ORDER BY date',
                    conn,
                    params=(symbol,)
                )
                if not df.empty:
                    df['date'] = pd.to_datetime(df['date'])
                    df = df.set_index('date')
                    return df
    
    df = download_data(symbol)
    
    if df is not None and not df.empty:
        df_copy = df.copy()
        df_copy['symbol'] = symbol
        df_copy['date'] = df_copy.index.strftime('%Y-%m-%d')
        df_copy = df_copy.reset_index(drop=True)
        
        with sqlite3.connect(DB_PATH) as conn:
            df_copy[['symbol', 'date', 'open', 'high', 'low', 'close', 'volume']].to_sql(
                'market_data', conn, if_exists='append', index=False
            )
            conn.execute(
                'INSERT OR REPLACE INTO cache_meta (symbol, last_updated, total_bars) VALUES (?, ?, ?)',
                (symbol, datetime.now().isoformat(), len(df_copy))
            )
            conn.commit()
    
    return df

# ── Process Single Symbol ──────────────────────────────────────────────────
def process_single_symbol(symbol, idx, total):
    try:
        df = get_cached_data(symbol)
        if df is not None and not df.empty:
            df = calculate_indicators(df)
            df = calculate_band_analysis(df)
            df = calculate_streak(df)
            df['symbol'] = symbol
            df = generate_signals(df)
            
            df['band_status'] = df.apply(get_band_status, axis=1)
            
            latest = df.iloc[-1:].copy()
            result = latest[[
                'symbol', 'date', 'open', 'high', 'low', 'close', 'volume',
                'trend', 'upper', 'lower', 'atr', 'trend_direction', 
                'position', 'signal',
                'streak_above_upper', 'streak_below_lower',
                'band_status'
            ]]
            
            return result, symbol, True, None
        else:
            return None, symbol, False, "No data"
            
    except Exception as e:
        return None, symbol, False, str(e)[:50]

# ── Process Symbols (PARALLEL) ─────────────────────────────────────────────
def process_symbols(symbols):
    results = []
    total = len(symbols)
    global processed_count
    
    print(f"  Processing {total} symbols with {MAX_WORKERS} parallel workers...")
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_symbol = {
            executor.submit(process_single_symbol, symbol, idx, total): (symbol, idx)
            for idx, symbol in enumerate(symbols, 1)
        }
        
        for future in as_completed(future_to_symbol):
            symbol, idx = future_to_symbol[future]
            try:
                result, sym, success, error = future.result()
                if success and result is not None:
                    results.append(result)
                    symbol_tokens.add(sym)
                    processed_count += 1
                    print(f"  ✅ [{idx}/{total}] {sym} done ({processed_count} total)")
                else:
                    if error:
                        print(f"  ❌ [{idx}/{total}] {sym} - {error}")
                    else:
                        print(f"  ❌ [{idx}/{total}] {sym} - Failed")
            except Exception as e:
                print(f"  ❌ [{idx}/{total}] {symbol} - Error: {e}")
    
    if results:
        return pd.concat(results, ignore_index=True)
    return pd.DataFrame()

# ── Update Excel Sheets ──────────────────────────────────────────────────────
@retry_on_failure(max_retries=3, delay=0.5, backoff=1.5)
def update_excel_sheets(df):
    global excel_name
    
    if df.empty:
        print("No data to update")
        return
    
    if excel_name is None:
        excel_name = get_excel_app()
        if excel_name is None:
            raise Exception("Cannot connect to Excel")
    
    try:
        # 1. Uptrend sheet
        uptrend = df[df['trend_direction'] == 'UP']
        uptrend_display = uptrend[['symbol', 'date', 'open', 'high', 'low', 'close', 'volume',
                                   'trend', 'upper', 'lower', 'atr', 'trend_direction', 
                                   'position', 'signal',
                                   'streak_above_upper',
                                   'band_status']].copy()
        
        try:
            sheet = excel_name.sheets["uptrend"]
            sheet.clear()
            sheet.range('A1').value = uptrend_display
            print(f"✅ Updated uptrend: {len(uptrend)} symbols")
        except:
            excel_name.sheets.add('uptrend', after=excel_name.sheets[-1])
            sheet = excel_name.sheets["uptrend"]
            sheet.range('A1').value = uptrend_display
            print(f"✅ Created uptrend: {len(uptrend)} symbols")
        
        # 2. Downtrend sheet
        downtrend = df[df['trend_direction'] == 'DOWN']
        downtrend_display = downtrend[['symbol', 'date', 'open', 'high', 'low', 'close', 'volume',
                                       'trend', 'upper', 'lower', 'atr', 'trend_direction', 
                                       'position', 'signal',
                                       'streak_below_lower',
                                       'band_status']].copy()
        
        try:
            sheet = excel_name.sheets["downtrend"]
            sheet.clear()
            sheet.range('A1').value = downtrend_display
            print(f"✅ Updated downtrend: {len(downtrend)} symbols")
        except:
            excel_name.sheets.add('downtrend', after=excel_name.sheets[-1])
            sheet = excel_name.sheets["downtrend"]
            sheet.range('A1').value = downtrend_display
            print(f"✅ Created downtrend: {len(downtrend)} symbols")
        
        # 3. Streak Analysis sheet
        streak_analysis = df[(df['streak_above_upper'] > 0) | (df['streak_below_lower'] > 0)].copy()
        
        if not streak_analysis.empty:
            streak_analysis = streak_analysis.sort_values(
                ['streak_above_upper', 'streak_below_lower'], 
                ascending=[False, False]
            )
            
            streak_display = streak_analysis[['symbol', 'date', 'close', 'upper', 'lower',
                                              'trend_direction', 'signal',
                                              'streak_above_upper', 'streak_below_lower',
                                              'band_status']].copy()
            
            try:
                sheet = excel_name.sheets["streak_analysis"]
                sheet.clear()
                sheet.range('A1').value = streak_display
                print(f"✅ Updated streak_analysis: {len(streak_analysis)} symbols with streaks")
            except:
                excel_name.sheets.add('streak_analysis', after=excel_name.sheets[-1])
                sheet = excel_name.sheets["streak_analysis"]
                sheet.range('A1').value = streak_display
                print(f"✅ Created streak_analysis: {len(streak_analysis)} symbols with streaks")
        else:
            print("ℹ️ No symbols with streaks > 0")
        
        print(f"\n📊 Summary:")
        print(f"  Uptrend: {len(uptrend)} (shows streak above upper)")
        print(f"  Downtrend: {len(downtrend)} (shows streak below lower)")
        print(f"  Streak Analysis: {len(streak_analysis) if 'streak_analysis' in locals() else 0} (symbols with streaks > 0)")
        print(f"  Total: {len(df)}")
        
    except Exception as e:
        raise Exception(f"Excel update error: {e}")

# ── Check New Symbols ─────────────────────────────────────────────────────────
def check_new_symbols():
    global symbol_tokens
    
    try:
        current_symbols = get_symbols_from_excel()
        
        if not current_symbols:
            return []
        
        new_symbols = [s for s in current_symbols if s not in symbol_tokens]
        
        if new_symbols:
            print(f"Found {len(new_symbols)} new symbols")
            if len(new_symbols) <= 5:
                print(f"  New symbols: {', '.join(new_symbols)}")
            else:
                print(f"  New symbols: {', '.join(new_symbols[:5])}...")
            return new_symbols
        return []
        
    except Exception as e:
        print(f"Error checking new symbols: {e}")
        return []

# ── Main Loop ────────────────────────────────────────────────────────────────
def main_loop():
    print("="*70)
    print("MARKET ANALYSIS SYSTEM (OPTIMIZED)")
    print("="*70)
    print(f"Excel file: {EXCEL_FILE}")
    print(f"Reading symbols from rows: 2 to 211")
    print(f"Symbol format: & -> _, - -> _, etc.")
    print(f"Parallel workers: {MAX_WORKERS}")
    print(f"Retry attempts: 3 with 0.5s delay")
    print(f"Checking for new symbols every 15 seconds...")
    print("Press Ctrl+C to stop")
    print("="*70)
    
    init_db()
    get_excel_app()
    
    while True:
        try:
            new_symbols = check_new_symbols()
            
            if new_symbols:
                print(f"\n🔄 Processing {len(new_symbols)} new symbols...")
                start_time = time.time()
                
                results_df = process_symbols(new_symbols)
                
                if not results_df.empty:
                    update_excel_sheets(results_df)
                    elapsed = time.time() - start_time
                    print(f"⏱️ Processing time: {elapsed:.1f} seconds")
                else:
                    print("No results to update")
            else:
                current_time = datetime.now().strftime('%H:%M:%S')
                print(f"\r⏳ Waiting... {current_time} | Processed: {processed_count} symbols", end='')
            
            time.sleep(15)
            
        except KeyboardInterrupt:
            print("\n\n🛑 Stopped by user")
            print(f"Total symbols processed: {processed_count}")
            break
        except Exception as e:
            print(f"\n❌ Error in main loop: {e}")
            time.sleep(15)

# ── Run ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    main_loop()
