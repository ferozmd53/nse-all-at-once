import asyncio
import aiohttp
import pandas as pd
from io import StringIO
from datetime import datetime, timedelta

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
            
            # Clean column names
            df.columns = df.columns.str.strip()
            df.columns = df.columns.str.replace('ï»¿', '')
            
            # Map columns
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
                    df[col] = df[col].astype(str).str.replace(',', '').str.strip()
                    df[col] = pd.to_numeric(df[col], errors='coerce')
            
            # Select and order columns
            columns = ["symbol", "series", "date", "open", "high", "low", "close",
                       "ltp", "prev_close", "volume", "value", "deliverable",
                       "deliverable_percent", "vwap", "trades"]
            
            existing_cols = [col for col in columns if col in df.columns]
            df = df[existing_cols]
            
            return symbol, df

    except Exception:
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
                    if response.status in (401, 403):
                        print(f"[INDEX WARNING] {index_name}: NSE access denied ({response.status})")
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
            print(f"[INDEX WARNING] {index_name}: NSE response has no date column. Fields: {list(df.columns)}")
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

        df["index_name"] = index_name
        ordered = [
            "index_name", "date", "open", "high", "low", "close",
            "volume", "turnover", "pe", "pb", "div_yield"
        ]
        df = df[[col for col in ordered if col in df.columns]]
        df = df.sort_values("date").drop_duplicates(subset=["date"], keep="last")
        df["date"] = df["date"].dt.strftime("%d-%b-%Y")
        return index_name, df.reset_index(drop=True)

    except Exception as exc:
        print(f"[INDEX WARNING] {index_name}: {exc}")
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
                print(f"[INDEX WARNING] Download task failed: {result}")
                continue

            # Every successful task should return (index_name, DataFrame).
            # Ignore malformed/None results safely.
            if not isinstance(result, (tuple, list)) or len(result) != 2:
                print(f"[INDEX WARNING] Ignoring invalid download result: {result!r}")
                continue

            index_name, df = result

            if index_name not in index_data:
                print(f"[INDEX WARNING] Unexpected index result: {index_name!r}")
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
                columns=["index_name", "date", "open", "high", "low", "close"]
            )

        output.append(merged)
        if verbose:
            print(f"[INDEX] {index_name}: {len(merged)} rows")

    return output

# ---------------------------------------------------------------------------
# AUTOMATIC STOCK / INDEX HISTORY
# ---------------------------------------------------------------------------

async def download_market_historical(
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

    if stock_items:
        if verbose:
            print(f"\\n[AUTO] {len(stock_items)} stock symbol(s) detected")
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
        if verbose:
            print(f"\\n[AUTO] {len(index_items)} index name(s) detected")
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

