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
    """
    Fetch historical daily OHLC data for one NSE index.

    Example index_name: "NIFTY BANK", "NIFTY 50", "NIFTY IT"
    Dates must be DD-MM-YYYY.

    NSE returns index records inside:
        data -> indexCloseOnlineRecords
    """
    url = "https://www.nseindia.com/api/historicalOR/indicesHistory"
    # NSE uses the shortened official label for this index. If that
    # returns an empty response, retry once with the full display name.
    api_index_names = [
        {
            "NIFTY FINANCIAL SERVICES": "NIFTY FIN SERVICE"
        }.get(index_name.upper(), index_name)
    ]
    if index_name.upper() == "NIFTY FINANCIAL SERVICES":
        api_index_names.append("NIFTY FINANCIAL SERVICES")

    try:
        payload = None
        records = []

        for api_index_name in api_index_names:
            params = {
                "indexType": api_index_name,
                "from": start,
                "to": end
            }

            async with session.get(url, params=params) as response:
                if response.status != 200:
                    if response.status == 401 or response.status == 403:
                        print(f"[INDEX WARNING] {index_name}: NSE access denied ({response.status})")
                    return index_name, pd.DataFrame()

                candidate_payload = await response.json(content_type=None)

            # NSE normally wraps records in data.indexCloseOnlineRecords.
            candidate_records = (
                candidate_payload.get("data", [])
                if isinstance(candidate_payload, dict) else []
            )
            if isinstance(candidate_records, dict):
                candidate_records = candidate_records.get("indexCloseOnlineRecords", [])
            if isinstance(candidate_records, list) and candidate_records:
                payload = candidate_payload
                records = candidate_records
                break

        if not records:
            return index_name, pd.DataFrame()

            df = pd.DataFrame(records)
            df.columns = df.columns.astype(str).str.strip()

            # NSE's index history API uses these EOD field names.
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
                "INDEX_NAME": "index_name"
            }
            df = df.rename(columns=column_mapping)

            # Handle alternate date/price names if NSE changes its response.
            aliases = {
                "TIMESTAMP": "date",
                "EOD_DATE": "date",
                "OPEN_INDEX_VAL": "open",
                "HIGH_INDEX_VAL": "high",
                "LOW_INDEX_VAL": "low",
                "CLOSE_INDEX_VAL": "close"
            }
            for old_name, new_name in aliases.items():
                if old_name in df.columns and new_name not in df.columns:
                    df = df.rename(columns={old_name: new_name})

            if "date" not in df.columns:
                return index_name, pd.DataFrame()

            # NSE index timestamps are normally DD-MMM-YYYY (e.g. 02-DEC-2026).
            # Parse known formats explicitly to avoid Pandas' per-value inference warning.
            date_values = df["date"].astype(str).str.strip()
            parsed_dates = pd.to_datetime(
                date_values, format="%d-%b-%Y", errors="coerce"
            )
            missing_dates = parsed_dates.isna()
            for date_format in ("%d-%m-%Y", "%Y-%m-%d"):
                if missing_dates.any():
                    parsed_dates.loc[missing_dates] = pd.to_datetime(
                        date_values.loc[missing_dates],
                        format=date_format,
                        errors="coerce"
                    )
                    missing_dates = parsed_dates.isna()
            df["date"] = parsed_dates
            df = df.dropna(subset=["date"])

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

            # Keep the caller's requested name in the returned DataFrame.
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

        results = await asyncio.gather(*tasks)

        for index_name, df in results:
            if not df.empty:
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

