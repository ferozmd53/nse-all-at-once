import asyncio
import aiohttp
import pandas as pd
from datetime import date, timedelta
import time
import requests

HEADERS = {
    "user-agent": (
        "Mozilla/5.0 "
        "(Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/137.0.0.0 Safari/537.36"
    ),
    "accept-language": "en-US,en;q=0.9",
    "accept": "application/json,text/plain,*/*"
}

def get_hist_data(symbol, from_date, to_date):
    """
    Fetch historical stock data (EQ series only) from NSE
    
    Args:
        symbol: Stock symbol (e.g., 'SBIN', 'RELIANCE')
        from_date: datetime.date object
        to_date: datetime.date object
    
    Returns:
        pandas DataFrame with historical data within the requested date range
    """
    session = requests.Session()
    
    headers = {
        "accept": "*/*",
        "accept-encoding": "gzip, deflate, br, zstd",
        "accept-language": "en-IN,en-US;q=0.9,en-GB;q=0.8,en;q=0.7",
        "cache-control": "no-cache",
        "pragma": "no-cache",
        "referer": "https://www.nseindia.com/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    session.headers.update(headers)
    
    session.get("https://www.nseindia.com/")
    time.sleep(1)
    session.get("https://www.nseindia.com/report-detail/eq_security")
    time.sleep(1)
    
    all_dfs = []
    current_date = from_date
    max_days = 365
    
    while current_date < to_date:
        next_date = current_date + timedelta(days=max_days)
        if next_date > to_date:
            next_date = to_date
        
        params = {
            'symbol': symbol,
            'from': current_date.strftime('%d-%m-%Y'),
            'to': next_date.strftime('%d-%m-%Y'),
            'type': 'priceVolumeDeliverable',
            'series': 'EQ'
        }
        
        response = session.get(
            "https://www.nseindia.com/api/historicalOR/generateSecurityWiseHistoricalData",
            params=params
        )
        
        if response.status_code == 200:
            data = response.json()
            if 'data' in data and data['data']:
                df = pd.DataFrame(data['data'])
                df = df[df['CH_SERIES'] == 'EQ']
                if not df.empty:
                    all_dfs.append(df)
        
        current_date = next_date + timedelta(days=1)
        time.sleep(2)
    
    if not all_dfs:
        return pd.DataFrame()
    
    df = pd.concat(all_dfs, ignore_index=True)
    df = df.drop_duplicates(subset=['CH_TIMESTAMP', 'CH_SYMBOL'], keep='first')
    df = df.sort_values('CH_TIMESTAMP')
    
    # Drop NSE's raw 'mTIMESTAMP' field to avoid name collision
    if 'mTIMESTAMP' in df.columns:
        df = df.drop(columns=['mTIMESTAMP'])
    
    # Convert UTC to IST to fix the date offset
    df['CH_TIMESTAMP'] = (
        pd.to_datetime(df['CH_TIMESTAMP'], utc=True)
        .dt.tz_convert('Asia/Kolkata')
        .dt.strftime('%d-%b-%Y')
    )
    
    # FILTER: Keep only data within the requested date range
    # Convert string dates to datetime for comparison
    df['DATE_OBJ'] = pd.to_datetime(df['CH_TIMESTAMP'], format='%d-%b-%Y')
    
    # Filter by date range (including the start and end dates)
    mask = (df['DATE_OBJ'] >= pd.Timestamp(from_date)) & (df['DATE_OBJ'] <= pd.Timestamp(to_date))
    df = df[mask]
    
    # Drop the temporary DATE_OBJ column
    df = df.drop(columns=['DATE_OBJ'])
    
    column_mapping = {
        'CH_TIMESTAMP': 'mTIMESTAMP',
        'CH_SERIES': 'SERIES',
        'CH_OPENING_PRICE': 'OPEN',
        'CH_TRADE_HIGH_PRICE': 'HIGH',
        'CH_TRADE_LOW_PRICE': 'LOW',
        'CH_PREVIOUS_CLS_PRICE': 'PREV_CLOSE',
        'CH_LAST_TRADED_PRICE': 'LTP',
        'CH_CLOSING_PRICE': 'CLOSE',
        'VWAP': 'VWAP',
        'CH_TOT_TRADED_QTY': 'VOLUME',
        'CH_TOT_TRADED_VAL': 'VALUE',
        'CH_TOTAL_TRADES': 'NO_OF_TRADES',
        'COP_DELIV_QTY': 'DELIVERY_QTY',
        'COP_DELIV_PERC': 'DELIVERY_PERCENT',
        'CH_SYMBOL': 'SYMBOL'
    }
    df = df.rename(columns=column_mapping)
    
    columns = ['SYMBOL', 'SERIES', 'mTIMESTAMP', 'PREV_CLOSE', 'OPEN', 'HIGH', 
               'LOW', 'LTP', 'CLOSE', 'VWAP', 'VOLUME', 'VALUE', 'NO_OF_TRADES',
               'DELIVERY_QTY', 'DELIVERY_PERCENT']
    df = df[columns]
    
    numeric_cols = ['PREV_CLOSE', 'OPEN', 'HIGH', 'LOW', 'LTP', 'CLOSE', 'VWAP', 
                    'VOLUME', 'VALUE', 'NO_OF_TRADES', 'DELIVERY_QTY', 'DELIVERY_PERCENT']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')
    
    df = df.reset_index(drop=True)
    
    return df

async def fetch_symbol(
    session,
    symbol,
    start,
    end,
    retries=3
):
    """
    Fetch historical data for a single symbol using async
    """
    url = (
        "https://www.nseindia.com/api/"
        "historicalOR/generateSecurityWiseHistoricalData"
    )

    params = {
        "from": start,
        "to": end,
        "symbol": symbol,
        "type": "priceVolumeDeliverable",
        "series": "EQ"
    }

    for attempt in range(retries):
        try:
            async with session.get(
                url,
                params=params
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    rows = data.get("data", [])
                    
                    if not rows:
                        return pd.DataFrame()
                    
                    df = pd.DataFrame(rows)
                    
                    if 'CH_SERIES' in df.columns:
                        df = df[df['CH_SERIES'] == 'EQ']
                    
                    if not df.empty:
                        # Drop any pre-existing 'date' field to avoid collision
                        if 'date' in df.columns:
                            df = df.drop(columns=['date'])
                        
                        # Convert UTC to IST to fix the date offset
                        if 'CH_TIMESTAMP' in df.columns:
                            df['CH_TIMESTAMP'] = (
                                pd.to_datetime(df['CH_TIMESTAMP'], utc=True)
                                .dt.tz_convert('Asia/Kolkata')
                                .dt.strftime('%d-%b-%Y')
                            )
                        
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
                        
                        columns = [
                            "symbol", "series", "date", "open", "high", "low", 
                            "close", "ltp", "prev_close", "volume", "value", 
                            "deliverable", "deliverable_percent", "vwap", "trades"
                        ]
                        existing_cols = [col for col in columns if col in df.columns]
                        df = df[existing_cols]
                        
                        numeric_cols = ['open', 'high', 'low', 'close', 'ltp', 
                                       'prev_close', 'volume', 'value', 'deliverable', 
                                       'deliverable_percent', 'vwap', 'trades']
                        for col in numeric_cols:
                            if col in df.columns:
                                df[col] = pd.to_numeric(df[col], errors='coerce')
                        
                        return df
                    return pd.DataFrame()
                else:
                    print(f"Attempt {attempt+1} for {symbol} failed with status {response.status}")
                    if attempt < retries - 1:
                        await asyncio.sleep(2 ** attempt)
                    
        except Exception as e:
            print(f"Attempt {attempt+1} for {symbol} error: {e}")
            if attempt < retries - 1:
                await asyncio.sleep(2 ** attempt)
    
    return pd.DataFrame()

async def download_historical(
    symbols,
    start,
    end
):
    """
    Download historical data for multiple symbols asynchronously
    """
    connector = aiohttp.TCPConnector(
        limit=5
    )

    timeout = aiohttp.ClientTimeout(
        total=30
    )

    async with aiohttp.ClientSession(
        headers=HEADERS,
        connector=connector,
        timeout=timeout
    ) as session:

        # Get NSE cookies first
        await session.get("https://www.nseindia.com")
        await asyncio.sleep(1)
        await session.get("https://www.nseindia.com/report-detail/eq_security")
        await asyncio.sleep(1)

        tasks = [
            fetch_symbol(
                session=session,
                symbol=symbol,
                start=start,
                end=end
            )
            for symbol in symbols
        ]

        result = await asyncio.gather(
            *tasks,
            return_exceptions=True
        )

        # Filter out exceptions and keep only DataFrames
        valid_results = []
        for r in result:
            if isinstance(r, pd.DataFrame):
                valid_results.append(r)
            elif isinstance(r, Exception):
                print(f"Task failed with error: {r}")
        
        return valid_results
