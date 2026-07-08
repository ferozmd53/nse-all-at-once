import numpy as np
import pandas as pd
from tvDatafeed import TvDatafeed, Interval
from datetime import datetime
import pandas as pd
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)
pd.set_option('display.max_colwidth', None)
# ── 1. Configuration ──────────────────────────────────────────────────────────
SYMBOLS = ["axisbank", "INFY",]
EXCHANGE = "NSE"
INTERVAL = Interval.in_daily
MAX_BARS = 5000
ATR_PERIOD = 200

# ── 2. Parameters ─────────────────────────────────────────────────────────────
flipMult   = 2.86
maxStepAtr = -0.034
bandMult   = 2.02
holdBars   = 0

def calculate_indicators(df):
    """Calculate trend, bands, and ATR for a single symbol"""
    df = df.copy()
    df.dropna(subset=["close"], inplace=True)
    
    # ── Handle date index ──────────────────────────────────────────────────────
    df['date'] = df.index
    if isinstance(df['date'].iloc[0], pd.Timestamp):
        df['date'] = df['date'].dt.strftime('%Y-%m-%d')
    
    high = df["high"].values.astype(np.float64)
    low = df["low"].values.astype(np.float64)
    close = df["close"].values.astype(np.float64)
    n = len(df)
    
    # ── 4. ATR Calculation ──────────────────────────────────────────────────────
    tr = np.empty(n)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i],
                    abs(high[i] - close[i-1]),
                    abs(low[i] - close[i-1]))
    
    atr = np.full(n, np.nan)
    atr[ATR_PERIOD - 1] = np.mean(tr[:ATR_PERIOD])
    for i in range(ATR_PERIOD, n):
        atr[i] = (atr[i-1] * (ATR_PERIOD - 1) + tr[i]) / ATR_PERIOD
    
    # ── 5. Trend Logic ────────────────────────────────────────────────────────────
    trend = np.full(n, np.nan)
    direction = np.zeros(n, dtype=int)
    bars_in = np.zeros(n, dtype=int)
    ext = np.zeros(n, dtype=int)
    
    for i in range(n):
        a = atr[i]
        if i == 0 or np.isnan(trend[i-1]) or np.isnan(a):
            trend[i] = close[i]
            direction[i] = 0
            bars_in[i] = 0
            ext[i] = 0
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
            if prev_dir == 1:
                trend[i] = prev_trend + stepSize
            elif prev_dir == -1:
                trend[i] = prev_trend - stepSize
            else:
                trend[i] = prev_trend
            direction[i] = prev_dir
            bars_in[i] = prev_bars + 1
            ext[i] = max(prev_ext - 1, 0)
    
    # ── 6. Bands ──────────────────────────────────────────────────────────────────
    upper = trend + atr * bandMult
    lower = trend - atr * bandMult
    mid = trend.copy()
    
    # ── 7. Add columns to DataFrame ──────────────────────────────────────────────
    df["trend"] = trend.round(2)
    df["upper"] = upper.round(2)
    df["lower"] = lower.round(2)
    df["mid"] = mid.round(2)
    df["atr"] = atr.round(4)
    df["direction"] = direction
    
    # Convert direction to text
    df["trend_direction"] = df["direction"].map({1: "UP", -1: "DOWN", 0: "NEUTRAL"})
    
    return df

def analyze_position(row):
    """Analyze current position relative to bands"""
    close = row['close']
    upper = row['upper']
    lower = row['lower']
    trend = row['trend']
    
    if close > upper:
        return "Overbought"
    elif close < lower:
        return "Oversold"
    elif close > trend:
        return "Bullish"
    elif close < trend:
        return "Bearish"
    else:
        return "Neutral"

def generate_signal(row):
    """Generate trading signals based on price action"""
    close = row['close']
    upper = row['upper']
    lower = row['lower']
    trend = row['trend']
    
    # Buy signals
    if close < lower and row['trend_direction'] == 'UP':
        return "STRONG BUY"
    elif close < trend and row['trend_direction'] == 'UP':
        return "BUY"
    # Sell signals
    elif close > upper and row['trend_direction'] == 'DOWN':
        return "STRONG SELL"
    elif close > trend and row['trend_direction'] == 'DOWN':
        return "SELL"
    else:
        return "HOLD"

# ── 8. Process multiple symbols ──────────────────────────────────────────────
tv = TvDatafeed()
all_results = []


for symbol in SYMBOLS:
    print(f"\n📊 Processing {symbol}...")
    try:
        # Fetch data
        df = tv.get_hist(symbol=symbol, exchange=EXCHANGE, 
                        interval=INTERVAL, n_bars=MAX_BARS)
        
        if df is None or df.empty:
            print(f"  ✗ Warning: No data for {symbol}")
            continue
        
        print(f"  ✓ Fetched {len(df)} bars")
        
        # Calculate indicators
        df = calculate_indicators(df)
        
        # Add symbol column
        df["symbol"] = symbol
        
        # Add analysis columns
        df['position'] = df.apply(analyze_position, axis=1)
        df['signal'] = df.apply(generate_signal, axis=1)
        
        # Select columns for output
        result = df[["symbol", "date", "open", "high", "low", "close", "volume",
                     "trend", "upper", "lower", "mid", "atr", 
                     "trend_direction", "position", "signal"]]
        
        # Keep only last 500 bars
        result = result.tail(500)
        
        all_results.append(result)
        print(f"  ✓ {symbol} processed successfully")
        
    except Exception as e:
        print(f"  ✗ Error processing {symbol}: {str(e)}")

# ── 9. Combine and display results ──────────────────────────────────────────
if all_results:
    combined_df = pd.concat(all_results, ignore_index=True)
    
    print(combined_df)


                

