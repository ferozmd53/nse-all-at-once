import asyncio
import aiohttp
import pandas as pd
from io import StringIO
from datetime import datetime, timedelta
import pandas as pd
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)
pd.set_option('display.max_colwidth', None)
HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "accept-language": "en-US,en;q=0.9",
    "accept": "application/json,text/plain,*/*"
}


async def fetch_symbol_csv(session, symbol, start, end):
    """Fetch historical data for a single symbol using CSV endpoint"""
    url = "https://www.nseindia.com/api/historicalOR/generateSecurityWiseHistoricalData"
    params = {
        "from": start,
        "to": end,
        "symbol": symbol,
        "type": "priceVolumeDeliverable",
        "series": "EQ",
        "csv": "true"
    }

    try:
        async with session.get(url, params=params) as response:
            if response.status != 200:
                return symbol, pd.DataFrame()
            
            csv_content = await response.text()
            
            # Remove BOM if present
            if csv_content.startswith('\ufeff'):
                csv_content = csv_content[1:]
            
            # Read CSV
            df = pd.read_csv(StringIO(csv_content))
            
            # Clean column names - remove spaces and special characters
            df.columns = df.columns.str.strip()
            df.columns = df.columns.str.replace('ï»¿', '')
            
            # Print columns for debugging (only if verbose)
            # print(f"Columns for {symbol}: {df.columns.tolist()}")
            
            # Map columns - EXACT match with CSV headers
            column_mapping = {
                'Symbol': 'symbol',
                'Series': 'series',
                'Date': 'date',
                'Prev Close': 'prev_close',
                'Open Price': 'open',
                'High Price': 'high',
                'Low Price': 'low',
                'Last Price': 'ltp',
                'Close Price': 'close',
                'Average Price': 'vwap',
                'Total Traded Quantity': 'volume',
                'Turnover ₹': 'value',
                'No. of Trades': 'trades',
                'Deliverable Qty': 'deliverable',
                '% Dly Qt to Traded Qty': 'deliverable_percent'
            }
            
            # Rename columns
            for old_name, new_name in column_mapping.items():
                if old_name in df.columns:
                    df = df.rename(columns={old_name: new_name})
            
            # Filter to ONLY the requested symbol
            if 'symbol' in df.columns:
                df = df[df['symbol'] == symbol]
            
            if 'series' in df.columns:
                df = df[df['series'] == 'EQ']
            
            if df.empty:
                return symbol, pd.DataFrame()
            
            # Convert date to proper format
            if 'date' in df.columns:
                try:
                    df['date'] = pd.to_datetime(df['date'], format='%d-%b-%Y')
                    df['date'] = df['date'].dt.strftime('%d-%b-%Y')
                except:
                    try:
                        df['date'] = pd.to_datetime(df['date'])
                        df['date'] = df['date'].dt.strftime('%d-%b-%Y')
                    except:
                        pass
            
            # Clean numeric columns - remove commas and convert
            numeric_cols = ['open', 'high', 'low', 'close', 'ltp', 'prev_close',
                           'volume', 'value', 'deliverable', 'deliverable_percent',
                           'vwap', 'trades']
            
            for col in numeric_cols:
                if col in df.columns:
                    # Remove commas and convert to numeric
                    df[col] = df[col].astype(str).str.replace(',', '').str.strip()
                    df[col] = pd.to_numeric(df[col], errors='coerce')
            
            # Select and order columns
            columns = ["symbol", "series", "date", "open", "high", "low", "close",
                       "ltp", "prev_close", "volume", "value", "deliverable",
                       "deliverable_percent", "vwap", "trades"]
            
            existing_cols = [col for col in columns if col in df.columns]
            df = df[existing_cols]
            
            return symbol, df

    except Exception as e:
        return symbol, pd.DataFrame()


async def download_historical(symbols, start, end, extra_days=10, max_concurrent=50, verbose=False):
    """
    Download historical data for multiple symbols using CSV endpoint (FAST)
    
    Args:
        symbols: List of stock symbols (e.g., ["SBIN", "RELIANCE", "TCS"])
        start: Start date (DD-MM-YYYY)
        end: End date (DD-MM-YYYY)
        extra_days: Extra days before start date (default: 10)
        max_concurrent: Max concurrent downloads (default: 50)
        verbose: Show progress (default: False)
    
    Returns:
        List of DataFrames in the SAME ORDER as symbols
    """
    
    if end is None:
        end = (datetime.now() - timedelta(days=1)).strftime('%d-%m-%Y')
    
    if start is None:
        start_obj = datetime.now() - timedelta(days=5000)
        start = start_obj.strftime('%d-%m-%Y')
    
    user_start = datetime.strptime(start, '%d-%m-%Y')
    user_end = datetime.strptime(end, '%d-%m-%Y')
    expanded_start = user_start - timedelta(days=extra_days)
    
    if verbose:
        print(f"📅 {start} to {end} ({extra_days} days extra)")
        print(f"🚀 Using CSV endpoint with {max_concurrent} concurrent connections")
    
    # Use 5-year chunks
    chunk_size_days = 1825  # 5 years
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
    
    if verbose:
        print(f"📊 Created {len(chunks)} chunks of {chunk_size_days} days each")
        print(f"📊 Total tasks: {len(symbols) * len(chunks)}")
    
    connector = aiohttp.TCPConnector(limit=max_concurrent)
    timeout = aiohttp.ClientTimeout(total=120)
    
    async with aiohttp.ClientSession(
        headers=HEADERS,
        connector=connector,
        timeout=timeout
    ) as session:
        
        await session.get("https://www.nseindia.com")
        await asyncio.sleep(0.3)
        await session.get("https://www.nseindia.com/report-detail/eq_security")
        await asyncio.sleep(0.3)
        
        # Create all tasks
        tasks = []
        for symbol in symbols:
            for chunk in chunks:
                tasks.append(fetch_symbol_csv(session, symbol, chunk['start'], chunk['end']))
        
        # Execute all tasks concurrently
        results = await asyncio.gather(*tasks)
        
        # Group results by symbol
        symbol_data = {symbol: [] for symbol in symbols}
        for sym, df in results:
            if not df.empty and sym in symbol_data:
                symbol_data[sym].append(df)
    
    # Process each symbol's data
    result_dfs = []
    for symbol in symbols:
        if symbol_data[symbol]:
            df_merged = pd.concat(symbol_data[symbol], ignore_index=True)
            df_merged = df_merged.drop_duplicates(subset=['date'], keep='first')
            
            df_merged['date_obj'] = pd.to_datetime(df_merged['date'], format='%d-%b-%Y')
            df_merged = df_merged.sort_values('date_obj')
            
            mask = (df_merged['date_obj'] >= user_start) & (df_merged['date_obj'] <= user_end)
            df_final = df_merged[mask].copy()
            df_final = df_final.drop(columns=['date_obj'])
            df_final = df_final.reset_index(drop=True)
            
            if 'symbol' in df_final.columns:
                df_final['symbol'] = symbol
            
            result_dfs.append(df_final)
            
            if verbose:
                if not df_final.empty:
                    print(f"  ✅ {symbol}: {len(df_final)} rows")
                else:
                    print(f"  ⚠️ {symbol}: No data")
        else:
            result_dfs.append(pd.DataFrame())
            if verbose:
                print(f"  ⚠️ {symbol}: No data")
    
    return result_dfs


# Usage
if __name__ == "__main__":
    from nselocaldb import symbols
    import time
    
    start_time = time.time()
    
    syms = symbols.fo()["symbol"].tolist()[2:4]
    
    result = asyncio.run(
        download_historical(
            symbols=syms,
            start="17-09-2018",
            end="04-07-2026",
            extra_days=5,
            max_concurrent=50,
            verbose=True
        )
    )
    
    final_df = pd.concat([df for df in result if not df.empty], ignore_index=True)
    print(final_df)
    print(f"\n⏱️ Time: {time.time() - start_time:.2f}s")
