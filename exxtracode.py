import pandas as pd
import requests
from io import StringIO
import time
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)

def get_nse_csv_clean(symbol, from_date, to_date, series="EQ"):
    """
    Fetch NSE data in CSV format and return clean DataFrame
    """
    url = "https://www.nseindia.com/api/historicalOR/generateSecurityWiseHistoricalData"
    params = {
        "from": from_date,
        "to": to_date,
        "symbol": symbol,
        "type": "priceVolumeDeliverable",
        "series": series,
        "csv": "true"
    }

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }

    # Get session cookies
    session = requests.Session()
    session.headers.update(headers)
    session.get("https://www.nseindia.com")
    time.sleep(0.5)
    session.get("https://www.nseindia.com/report-detail/eq_security")
    time.sleep(0.5)

    # Fetch CSV
    response = session.get(url, params=params, timeout=30)

    if response.status_code != 200:
        print(f"Error: {response.status_code}")
        return pd.DataFrame()

    # Clean the CSV content - Remove BOM
    csv_content = response.text
    if csv_content.startswith('\ufeff'):
        csv_content = csv_content[1:]

    # Read CSV
    df = pd.read_csv(StringIO(csv_content))

    # Clean column names
    df.columns = df.columns.str.strip()
    df.columns = df.columns.str.replace('ï»¿', '')

    # Define column mapping
    column_mapping = {
        'Symbol': 'SYMBOL',
        'Series': 'SERIES',
        'Date': 'DATE',
        'Prev Close': 'PREV_CLOSE',
        'Open Price': 'OPEN',
        'High Price': 'HIGH',
        'Low Price': 'LOW',
        'Last Price': 'LTP',
        'Close Price': 'CLOSE',
        'Average Price': 'VWAP',
        'Total Traded Quantity': 'VOLUME',
        'Turnover ₹': 'VALUE',
        'No. of Trades': 'TRADES',
        'Deliverable Qty': 'DELIVERY_QTY',
        '% Dly Qt to Traded Qty': 'DELIVERY_PERCENT'
    }

    for old_name, new_name in column_mapping.items():
        if old_name in df.columns:
            df = df.rename(columns={old_name: new_name})

    numeric_cols = ['PREV_CLOSE', 'OPEN', 'HIGH', 'LOW', 'LTP', 'CLOSE', 'VWAP',
                    'VOLUME', 'VALUE', 'TRADES', 'DELIVERY_QTY', 'DELIVERY_PERCENT']

    for col in numeric_cols:
        if col in df.columns:
            df[col] = df[col].astype(str).str.replace(',', '').str.strip()
            df[col] = pd.to_numeric(df[col], errors='coerce')

    if 'DATE' in df.columns:
        try:
            df['DATE'] = pd.to_datetime(df['DATE'], format='%d-%b-%Y')
            df['DATE'] = df['DATE'].dt.strftime('%d-%b-%Y')
        except Exception:
            try:
                df['DATE'] = pd.to_datetime(df['DATE'])
                df['DATE'] = df['DATE'].dt.strftime('%d-%b-%Y')
            except Exception:
                pass

    if series == 'EQ' and 'SERIES' in df.columns:
        df = df[df['SERIES'] == 'EQ']

    columns = ['SYMBOL', 'SERIES', 'DATE', 'PREV_CLOSE', 'OPEN', 'HIGH', 'LOW',
               'LTP', 'CLOSE', 'VWAP', 'VOLUME', 'VALUE', 'TRADES',
               'DELIVERY_QTY', 'DELIVERY_PERCENT']

    existing_columns = [col for col in columns if col in df.columns]
    df = df[existing_columns]

    return df.reset_index(drop=True)


def fetch_chunk_parallel(symbol, chunk_start_str, current_end_str, series):
    """Fetch a single chunk - used for parallel processing"""
    return get_nse_csv_clean(
        symbol=symbol,
        from_date=chunk_start_str,
        to_date=current_end_str,
        series=series
    )


def get_hist_data_auto(symbol, from_date=None, to_date=None, days=5000, series="EQ", 
                       max_workers=5, extra_days=30):
    """
    Fast version: Fetch chunks in parallel with ONLY 30 days extra
    
    Args:
        extra_days: Number of extra days to fetch before from_date (default: 30)
    """
    if to_date is None:
        to_date = (datetime.now() - timedelta(days=1)).strftime('%d-%m-%Y')

    if from_date is None:
        from_date_obj = datetime.now() - timedelta(days=days)
        from_date = from_date_obj.strftime('%d-%m-%Y')

    user_start = datetime.strptime(from_date, '%d-%m-%Y')
    user_end = datetime.strptime(to_date, '%d-%m-%Y')
    total_days = (user_end - user_start).days
    total_years = total_days / 365

    print(f"\n📅 USER REQUESTED: {from_date} to {to_date}")
    print(f"📊 Total: {total_days} days ({total_years:.1f} years)")
    print(f"📊 Extra: {extra_days} days before from_date")

    # Use 5-year chunks
    chunk_size_days = 1825  # 5 years
    
    # Calculate expanded start (ONLY 30 days extra)
    expanded_start = user_start - timedelta(days=extra_days)
    
    print(f"🔍 Auto Expanded: {expanded_start.strftime('%d-%m-%Y')} to {to_date} ({extra_days} days extra)")
    
    # Calculate chunks
    total_range_days = (user_end - expanded_start).days
    num_chunks = max(1, (total_range_days + chunk_size_days - 1) // chunk_size_days)

    print(f"🔍 Auto-detected: {num_chunks} chunk(s) of 5 years each")
    print(f"🚀 Fetching chunks in parallel (max {max_workers} workers)...")
    print("-" * 60)

    # Prepare all chunk parameters
    chunk_params = []
    current_end = user_end

    while current_end > expanded_start:
        chunk_start = current_end - timedelta(days=chunk_size_days)
        if chunk_start < expanded_start:
            chunk_start = expanded_start

        if chunk_start >= current_end:
            break

        chunk_start_str = chunk_start.strftime('%d-%m-%Y')
        current_end_str = current_end.strftime('%d-%m-%Y')
        chunk_days = (current_end - chunk_start).days

        chunk_params.append({
            'symbol': symbol,
            'chunk_start_str': chunk_start_str,
            'current_end_str': current_end_str,
            'series': series,
            'chunk_days': chunk_days
        })

        current_end = chunk_start - timedelta(days=1)

    # Fetch chunks in parallel
    all_chunks = []
    total_rows_all_chunks = 0
    chunk_count = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_chunk = {}
        for idx, params in enumerate(chunk_params):
            future = executor.submit(
                fetch_chunk_parallel,
                params['symbol'],
                params['chunk_start_str'],
                params['current_end_str'],
                params['series']
            )
            future_to_chunk[future] = (idx, params)

        for future in as_completed(future_to_chunk):
            idx, params = future_to_chunk[future]
            df = future.result()

            if not df.empty:
                all_chunks.append(df)
                chunk_count += 1
                chunk_rows = len(df)
                total_rows_all_chunks += chunk_rows
                actual_start = df['DATE'].iloc[-1] if len(df) > 0 else "N/A"
                actual_end = df['DATE'].iloc[0] if len(df) > 0 else "N/A"
                print(f"  ✅ Chunk {chunk_count}: {params['chunk_start_str']} to {params['current_end_str']} ({params['chunk_days']} days) -> {chunk_rows} rows")
            else:
                print(f"  ⚠️ Chunk {idx+1}: No data")

    if not all_chunks:
        print("❌ No data found")
        return pd.DataFrame()

    # MERGE ALL CHUNKS into ONE DataFrame
    print(f"\n🔄 Merging {len(all_chunks)} chunks into ONE DataFrame...")
    df_merged = pd.concat(all_chunks, ignore_index=True)

    # Remove duplicates
    df_merged = df_merged.drop_duplicates(subset=['DATE'], keep='first')

    # Sort chronologically
    df_merged['DATE_OBJ'] = pd.to_datetime(df_merged['DATE'], format='%d-%b-%Y')
    df_merged = df_merged.sort_values('DATE_OBJ')

    # Filter EXACTLY to user requested date range (NOT expanded)
    mask = (df_merged['DATE_OBJ'] >= user_start) & (df_merged['DATE_OBJ'] <= user_end)
    df_final = df_merged[mask].copy()
    df_final = df_final.drop(columns=['DATE_OBJ'])
    df_final = df_final.reset_index(drop=True)

    # Check if we actually got data from the extra days
    extra_mask = (df_merged['DATE_OBJ'] >= expanded_start) & (df_merged['DATE_OBJ'] < user_start)
    df_extra = df_merged[extra_mask].copy()
    if 'DATE_OBJ' in df_extra.columns:
        df_extra = df_extra.drop(columns=['DATE_OBJ'])
    
    print(f"\n📊 Extra data fetched: {len(df_extra)} rows from extra {extra_days} days")

    # SUMMARY
    print("\n" + "=" * 70)
    print("📊 FINAL RESULTS")
    print("=" * 70)
    print(f"📅 USER REQUESTED: {from_date} to {to_date}")

    if df_final.empty:
        print("❌ No data found in user's requested date range!")
    else:
        first_date_str = df_final['DATE'].iloc[0]
        last_date_str = df_final['DATE'].iloc[-1]
        first_date = datetime.strptime(first_date_str, '%d-%b-%Y')
        last_date = datetime.strptime(last_date_str, '%d-%b-%Y')

        print(f"📅 DATA RETURNED: {first_date_str} to {last_date_str}")
        print(f"📊 Total rows in FINAL DataFrame: {len(df_final)}")

        if first_date > user_start:
            missing_days = (first_date - user_start).days
            print(f"⚠️ Missing: {user_start.strftime('%d-%b-%Y')} to {first_date.strftime('%d-%b-%Y')} ({missing_days} days)")

        if last_date < user_end:
            missing_days = (user_end - last_date).days
            print(f"⚠️ Missing: {last_date.strftime('%d-%b-%Y')} to {user_end.strftime('%d-%b-%Y')} ({missing_days} days)")

        if first_date == user_start and last_date == user_end:
            print("✅ PERFECT MATCH: Complete data available!")

    print("=" * 70)

    # Return the extra data as well (optional)
    return df_final, df_extra


# Usage
if __name__ == "__main__":
    import time
    start = time.time()

    # Fetch with ONLY 30 days extra
    df_final, df_extra = get_hist_data_auto(
        symbol="SBIN",
        from_date="17-10-2018",
        to_date="04-07-2026",
        series="EQ",
        max_workers=5,
        extra_days=10  # ONLY 30 days extra instead of 5 years
    )

    print(f"\n⏱️ Time taken: {time.time() - start:.2f} seconds")

    print(f"\n{'='*70}")
    print(f"FINAL MERGED DATAFRAME (Sorted Chronologically)")
    print(f"{'='*70}")
    print(f"Shape: {df_final.shape}")
    print(f"Total rows: {len(df_final)}")
    print(f"Columns: {df_final.columns.tolist()}")
    print("\nFirst 5 rows (Oldest):")
    print(df_final.head())
    print("\nLast 5 rows (Newest):")
    print(df_final.tail())

    if not df_extra.empty:
        print(f"\n{'='*70}")
        print(f"EXTRA DATA (30 days before from_date)")
        print(f"{'='*70}")
        print(f"Shape: {df_extra.shape}")
        print(f"Rows: {len(df_extra)}")
        print(df_extra.head())
