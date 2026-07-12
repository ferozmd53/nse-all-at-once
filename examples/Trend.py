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

# ── Settings ──────────────────────────────────────────────────────────────────
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)

EXCHANGE = "NSE"
INTERVAL = Interval.in_daily
MAX_BARS = 5000
ATR_PERIOD = 200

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
    Tries multiple strategies:
    1. Replace & with _ (GVT&D -> GVT_D)
    2. If that fails, try alternative replacements
    """
    if not symbol:
        return symbol
    
    # Convert to string and uppercase
    symbol = str(symbol).strip().upper()
    original = symbol
    
    # Strategy 1: Replace & with _
    symbol = symbol.replace('&', '_')
    
    # Strategy 2: Replace other special characters
    symbol = symbol.replace('-', '_')
    symbol = symbol.replace('.', '_')
    symbol = symbol.replace('/', '_')
    symbol = symbol.replace(' ', '_')
    symbol = symbol.replace('*', '_')
    symbol = symbol.replace('+', '_')
    symbol = symbol.replace('@', '_')
    symbol = symbol.replace('#', '_')
    
    # Remove any remaining special characters except underscore and alphanumeric
    symbol = re.sub(r'[^A-Z0-9_]', '', symbol)
    
    # Remove consecutive underscores
    symbol = re.sub(r'_+', '_', symbol)
    
    # Remove leading/trailing underscores
    symbol = symbol.strip('_')
    
    # If symbol is empty after formatting, try alternative
    if not symbol:
        # Strategy 3: Try removing special characters entirely
        symbol = re.sub(r'[^A-Z0-9]', '', original)
    
    return symbol

# ── Retry Decorator ──────────────────────────────────────────────────────────
def retry_on_failure(max_retries=5, delay=2, backoff=2):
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
                        print(f"  ⚠️ Connection lost (attempt {retries}/{max_retries})")
                    elif "timeout" in error_msg.lower():
                        print(f"  ⚠️ Timeout (attempt {retries}/{max_retries})")
                    else:
                        print(f"  ⚠️ Error (attempt {retries}/{max_retries}): {error_msg[:50]}")
                    
                    if retries >= max_retries:
                        print(f"  ❌ Failed after {max_retries} attempts")
                        raise
                    
                    print(f"  🔄 Retrying in {current_delay} seconds...")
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
    """Get or create Excel application with error handling"""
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

@retry_on_failure(max_retries=5, delay=1, backoff=2)
def get_symbols_from_excel():
    """Read symbols from preopen sheet - rows 2 to 211"""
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
    open_price = df["open"].values.astype(np.float64)
    n = len(df)
    
    # ATR
    tr = np.empty(n)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i-1]), abs(low[i] - close[i-1]))
    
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

# ── Additional Analysis ──────────────────────────────────────────────────────
def calculate_band_analysis(df):
    """
    Calculate how many days open/close are above upper or below lower band
    """
    df = df.copy()
    
    # Initialize counters
    df['days_above_upper'] = 0
    df['days_below_lower'] = 0
    df['days_open_above_upper'] = 0
    df['days_open_below_lower'] = 0
    df['days_close_above_upper'] = 0
    df['days_close_below_lower'] = 0
    
    # Rolling count for last N days (default 20)
    lookback = 20
    
    for i in range(lookback, len(df)):
        # Count days where close is above upper band
        df.loc[df.index[i], 'days_close_above_upper'] = sum(df['close'][i-lookback:i] > df['upper'][i-lookback:i])
        
        # Count days where close is below lower band
        df.loc[df.index[i], 'days_close_below_lower'] = sum(df['close'][i-lookback:i] < df['lower'][i-lookback:i])
        
        # Count days where open is above upper band
        df.loc[df.index[i], 'days_open_above_upper'] = sum(df['open'][i-lookback:i] > df['upper'][i-lookback:i])
        
        # Count days where open is below lower band
        df.loc[df.index[i], 'days_open_below_lower'] = sum(df['open'][i-lookback:i] < df['lower'][i-lookback:i])
        
        # Total days above upper (open or close)
        df.loc[df.index[i], 'days_above_upper'] = df.loc[df.index[i], 'days_open_above_upper'] + df.loc[df.index[i], 'days_close_above_upper']
        
        # Total days below lower (open or close)
        df.loc[df.index[i], 'days_below_lower'] = df.loc[df.index[i], 'days_open_below_lower'] + df.loc[df.index[i], 'days_close_below_lower']
    
    return df

def get_band_status(row):
    """Determine current band status"""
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

def calculate_streak(df):
    """Calculate consecutive days above upper or below lower"""
    df = df.copy()
    
    df['streak_above_upper'] = 0
    df['streak_below_lower'] = 0
    
    streak_above = 0
    streak_below = 0
    
    for i in range(len(df)):
        # Check if close is above upper
        if df.loc[df.index[i], 'close'] > df.loc[df.index[i], 'upper']:
            streak_above += 1
            streak_below = 0
        else:
            streak_above = 0
        
        # Check if close is below lower
        if df.loc[df.index[i], 'close'] < df.loc[df.index[i], 'lower']:
            streak_below += 1
            streak_above = 0
        else:
            streak_below = 0
        
        df.loc[df.index[i], 'streak_above_upper'] = streak_above
        df.loc[df.index[i], 'streak_below_lower'] = streak_below
    
    return df

# ── Data Download with Retry ─────────────────────────────────────────────────
@retry_on_failure(max_retries=5, delay=2, backoff=2)
def download_data(symbol):
    """Download data with retry on connection failure"""
    tv = TvDatafeed()
    df = tv.get_hist(symbol=symbol, exchange=EXCHANGE, interval=INTERVAL, n_bars=MAX_BARS)
    
    if df is None:
        raise Exception(f"No data received for {symbol}")
    
    return df

def get_cached_data(symbol):
    """Get data from cache or download with retry"""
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
    
    print(f"  🌐 Downloading {symbol}...")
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

# ── Process Symbols ──────────────────────────────────────────────────────────
def process_symbols(symbols):
    """Process symbols and return results with band analysis"""
    results = []
    total = len(symbols)
    global processed_count
    
    for idx, symbol in enumerate(symbols, 1):
        try:
            print(f"  [{idx}/{total}] {symbol}...")
            
            df = get_cached_data(symbol)
            if df is not None and not df.empty:
                df = calculate_indicators(df)
                df = calculate_band_analysis(df)
                df = calculate_streak(df)
                df['symbol'] = symbol
                df = generate_signals(df)
                
                # Add band status
                df['band_status'] = df.apply(get_band_status, axis=1)
                
                # Get latest row with all analysis
                latest = df.iloc[-1:].copy()
                results.append(latest[[
                    'symbol', 'date', 'open', 'high', 'low', 'close', 'volume',
                    'trend', 'upper', 'lower', 'atr', 'trend_direction', 
                    'position', 'signal',
                    'days_above_upper', 'days_below_lower',
                    'days_open_above_upper', 'days_open_below_lower',
                    'days_close_above_upper', 'days_close_below_lower',
                    'streak_above_upper', 'streak_below_lower',
                    'band_status'
                ]])
                
                symbol_tokens.add(symbol)
                processed_count += 1
                print(f"  ✅ {symbol} done ({processed_count} total)")
            else:
                print(f"  ❌ {symbol} - No data")
                
        except Exception as e:
            print(f"  ❌ {symbol} - Error: {e}")
    
    if results:
        return pd.concat(results, ignore_index=True)
    return pd.DataFrame()

# ── Update Excel Sheets ──────────────────────────────────────────────────────
@retry_on_failure(max_retries=5, delay=1, backoff=2)
def update_excel_sheets(df):
    """Update Excel with multiple sheets"""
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
        try:
            sheet = excel_name.sheets["uptrend"]
            sheet.clear()
            sheet.range('A1').value = uptrend
            print(f"✅ Updated uptrend: {len(uptrend)} symbols")
        except:
            excel_name.sheets.add('uptrend', after=excel_name.sheets[-1])
            sheet = excel_name.sheets["uptrend"]
            sheet.range('A1').value = uptrend
            print(f"✅ Created uptrend: {len(uptrend)} symbols")
        
        # 2. Downtrend sheet
        downtrend = df[df['trend_direction'] == 'DOWN']
        try:
            sheet = excel_name.sheets["downtrend"]
            sheet.clear()
            sheet.range('A1').value = downtrend
            print(f"✅ Updated downtrend: {len(downtrend)} symbols")
        except:
            excel_name.sheets.add('downtrend', after=excel_name.sheets[-1])
            sheet = excel_name.sheets["downtrend"]
            sheet.range('A1').value = downtrend
            print(f"✅ Created downtrend: {len(downtrend)} symbols")
        
        # 3. Band Analysis sheet (NEW)
        band_analysis = df[[
            'symbol', 'date', 'close', 'upper', 'lower',
            'days_above_upper', 'days_below_lower',
            'days_open_above_upper', 'days_open_below_lower',
            'days_close_above_upper', 'days_close_below_lower',
            'streak_above_upper', 'streak_below_lower',
            'band_status', 'trend_direction', 'signal'
        ]]
        
        # Filter for symbols that have touched bands
        band_analysis = band_analysis[
            (band_analysis['days_above_upper'] > 0) | 
            (band_analysis['days_below_lower'] > 0) |
            (band_analysis['streak_above_upper'] > 0) |
            (band_analysis['streak_below_lower'] > 0)
        ]
        
        try:
            sheet = excel_name.sheets["band_analysis"]
            sheet.clear()
            sheet.range('A1').value = band_analysis
            print(f"✅ Updated band_analysis: {len(band_analysis)} symbols")
        except:
            excel_name.sheets.add('band_analysis', after=excel_name.sheets[-1])
            sheet = excel_name.sheets["band_analysis"]
            sheet.range('A1').value = band_analysis
            print(f"✅ Created band_analysis: {len(band_analysis)} symbols")
        
        # 4. Summary sheet
        summary_data = {
            'Metric': [
                'Total Symbols', 
                'Uptrend', 
                'Downtrend',
                'Neutral',
                'Above Upper Band',
                'Below Lower Band',
                'Within Bands',
                'Max Streak Above Upper',
                'Max Streak Below Lower',
                'Symbols with Streak > 5',
                'Symbols with Open Above Upper',
                'Symbols with Open Below Lower'
            ],
            'Value': [
                len(df),
                len(df[df['trend_direction'] == 'UP']),
                len(df[df['trend_direction'] == 'DOWN']),
                len(df[df['trend_direction'] == 'NEUTRAL']),
                len(df[df['band_status'].str.contains('ABOVE_UPPER', na=False)]),
                len(df[df['band_status'].str.contains('BELOW_LOWER', na=False)]),
                len(df[df['band_status'] == 'WITHIN_BANDS']),
                df['streak_above_upper'].max() if not df.empty else 0,
                df['streak_below_lower'].max() if not df.empty else 0,
                len(df[df['streak_above_upper'] > 5]) + len(df[df['streak_below_lower'] > 5]),
                len(df[df['days_open_above_upper'] > 0]),
                len(df[df['days_open_below_lower'] > 0])
            ]
        }
        summary_df = pd.DataFrame(summary_data)
        
        try:
            sheet = excel_name.sheets["summary"]
            sheet.clear()
            sheet.range('A1').value = summary_df
            print(f"✅ Updated summary")
        except:
            excel_name.sheets.add('summary', after=excel_name.sheets[-1])
            sheet = excel_name.sheets["summary"]
            sheet.range('A1').value = summary_df
            print(f"✅ Created summary")
        
        print(f"\n📊 Summary:")
        print(f"  Uptrend: {len(uptrend)}")
        print(f"  Downtrend: {len(downtrend)}")
        print(f"  Band Analysis: {len(band_analysis)}")
        print(f"  Total: {len(df)}")
        
    except Exception as e:
        raise Exception(f"Excel update error: {e}")

# ── Check New Symbols ─────────────────────────────────────────────────────────
def check_new_symbols():
    """Check for new symbols and process them"""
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
    """Main processing loop"""
    print("="*70)
    print("MARKET ANALYSIS SYSTEM")
    print("="*70)
    print(f"Excel file: {EXCEL_FILE}")
    print(f"Reading symbols from rows: 2 to 211")
    print(f"Symbol format: & -> _, - -> _, etc.")
    print(f"Retry attempts: 5 per operation")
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
