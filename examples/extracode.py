import asyncio
import aiohttp
import pandas as pd
from datetime import datetime, timedelta
from nselocaldb import symbols
import time


pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)
pd.set_option('display.max_colwidth', None)
HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "accept-language": "en-US,en;q=0.9",
    "accept": "application/json,text/plain,*/*"
}


async def fetch_symbol(session, symbol, start, end):
    """Fetch historical data for a single symbol"""
    url = "https://www.nseindia.com/api/historicalOR/generateSecurityWiseHistoricalData"
    params = {
        "from": start,
        "to": end,
        "symbol": symbol,
        "type": "priceVolumeDeliverable",
        "series": "EQ"
    }

    try:
        async with session.get(url, params=params) as response:
            data = await response.json()
            rows = data.get("data", [])
            if not rows:
                return pd.DataFrame()

            df = pd.DataFrame(rows)
            
            if 'CH_SERIES' in df.columns:
                df = df[df['CH_SERIES'] == 'EQ']

            df = df.rename(columns={
                "CH_SYMBOL": "symbol",
                "CH_SERIES": "series",
                "CH_TIMESTAMP": "date",
                "CH_OPENING_PRICE": "open",
                "CH_TRADE_HIGH_PRICE": "high",
                "CH_TRADE_LOW_PRICE": "low",
                "CH_CLOSING_PRICE": "close",
                "CH_LAST_TRADED_PRICE": "ltp",
                "CH_PREVIOUS_CLS_PRICE": "prev_close",
                "CH_TOT_TRADED_QTY": "volume",
                "CH_TOT_TRADED_VAL": "value",
                "COP_DELIV_QTY": "deliverable",
                "COP_DELIV_PERC": "deliverable_percent",
                "VWAP": "vwap",
                "CH_TOTAL_TRADES": "trades"
            })

            if 'date' in df.columns:
                df['date'] = pd.to_datetime(df['date'], utc=True)
                df['date'] = df['date'].dt.tz_convert('Asia/Kolkata')
                df['date'] = df['date'].dt.strftime('%d-%b-%Y')

            df = df[["symbol", "series", "date", "open", "high", "low", "close",
                     "ltp", "prev_close", "volume", "value", "deliverable",
                     "deliverable_percent", "vwap", "trades"]]

            numeric_cols = ['open', 'high', 'low', 'close', 'ltp', 'prev_close',
                           'volume', 'value', 'deliverable', 'deliverable_percent',
                           'vwap', 'trades']
            for col in numeric_cols:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors='coerce')

            return df

    except Exception:
        return pd.DataFrame()


async def download_historical_auto(symbols, from_date=None, to_date=None, 
                                   extra_days=10, max_concurrent=20, verbose=False):
    
    if to_date is None:
        to_date = (datetime.now() - timedelta(days=1)).strftime('%d-%m-%Y')
    
    if from_date is None:
        from_date_obj = datetime.now() - timedelta(days=5000)
        from_date = from_date_obj.strftime('%d-%m-%Y')
    
    user_start = datetime.strptime(from_date, '%d-%m-%Y')
    user_end = datetime.strptime(to_date, '%d-%m-%Y')
    expanded_start = user_start - timedelta(days=extra_days)
    
    if verbose:
        print(f"📅 {from_date} to {to_date} ({extra_days} days extra)")
    
    # Create 90-day chunks
    chunk_size_days = 90
    chunks = []
    current_end = user_end
    
    while current_end > expanded_start:
        chunk_start = current_end - timedelta(days=chunk_size_days)
        if chunk_start < expanded_start:
            chunk_start = expanded_start
        if chunk_start >= current_end:
            break
        chunks.append({
            'start': chunk_start.strftime('%d-%m-%Y'),
            'end': current_end.strftime('%d-%m-%Y')
        })
        current_end = chunk_start - timedelta(days=1)
    
    connector = aiohttp.TCPConnector(limit=max_concurrent)
    timeout = aiohttp.ClientTimeout(total=60)
    
    async with aiohttp.ClientSession(
        headers=HEADERS,
        connector=connector,
        timeout=timeout
    ) as session:
        
        await session.get("https://www.nseindia.com")
        await asyncio.sleep(0.1)
        await session.get("https://www.nseindia.com/report-detail/eq_security")
        await asyncio.sleep(0.1)
        
        # Create tasks for all symbols and chunks
        all_tasks = []
        for symbol in symbols:
            for chunk in chunks:
                task = fetch_symbol(session, symbol, chunk['start'], chunk['end'])
                all_tasks.append((symbol, chunk, task))
        
        # Execute all tasks concurrently
        results = []
        for symbol, chunk, task in all_tasks:
            df = await task
            if not df.empty:
                results.append((symbol, chunk, df))
    
    if not results:
        return {}
    
    # Combine results for each symbol
    symbol_data = {}
    
    for symbol in symbols:
        symbol_dfs = [df for s, chunk, df in results if s == symbol]
        
        if not symbol_dfs:
            symbol_data[symbol] = pd.DataFrame()
            continue
        
        df_merged = pd.concat(symbol_dfs, ignore_index=True)
        df_merged = df_merged.drop_duplicates(subset=['date'], keep='first')
        
        df_merged['date_obj'] = pd.to_datetime(df_merged['date'], format='%d-%b-%Y')
        df_merged = df_merged.sort_values('date_obj')
        
        # Filter to user's exact date range
        mask = (df_merged['date_obj'] >= user_start) & (df_merged['date_obj'] <= user_end)
        df_final = df_merged[mask].copy()
        df_final = df_final.drop(columns=['date_obj'])
        df_final = df_final.reset_index(drop=True)
        
        symbol_data[symbol] = df_final
        
        if verbose:
            print(f"  ✅ {symbol}: {len(df_final)} rows")
    
    return symbol_data


# Usage
if __name__ == "__main__":

    start = time.time()
    
    # Multiple symbols - download all in parallel
    syms = symbols.fo()["symbol"].tolist()[:3]
    print(syms)
    result = asyncio.run(
        download_historical_auto(
            symbols=syms,
            from_date="01-07-2026",
            to_date="04-07-2026",
            extra_days=5,
            max_concurrent=20,
            verbose=True
        )
    )
    
    # MERGE ALL SYMBOLS INTO ONE DATAFRAME
    final_df = pd.concat([df for df in result.values() if not df.empty], ignore_index=True)
    print(final_df)

