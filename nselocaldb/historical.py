async def fetch_symbol(
    session,
    symbol,
    start,
    end,
    retries=3
):
    """
    Fetch historical data for a single symbol using async with retries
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
            # Ensure we have fresh cookies
            await session.get("https://www.nseindia.com")
            await session.get("https://www.nseindia.com/report-detail/eq_security")
            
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
                    
                    # Keep only clean columns that exist
                    columns = [
                        "symbol", "series", "date", "open", "high", "low", 
                        "close", "ltp", "prev_close", "volume", "value", 
                        "deliverable", "deliverable_percent", "vwap", "trades"
                    ]
                    existing_cols = [col for col in columns if col in df.columns]
                    df = df[existing_cols]
                    
                    df['date'] = df['date'].astype(str)
                    
                    # Convert numeric columns
                    numeric_cols = ['open', 'high', 'low', 'close', 'ltp', 
                                   'prev_close', 'volume', 'value', 'deliverable', 
                                   'deliverable_percent', 'vwap', 'trades']
                    for col in numeric_cols:
                        if col in df.columns:
                            df[col] = pd.to_numeric(df[col], errors='coerce')
                    
                    return df
                else:
                    print(f"Attempt {attempt+1} for {symbol} failed with status {response.status}")
                    
        except Exception as e:
            print(f"Attempt {attempt+1} for {symbol} error: {e}")
            if attempt < retries - 1:
                await asyncio.sleep(2 ** attempt)  # Exponential backoff
    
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
        limit=5  # Reduced from 25 to avoid rate limiting
    )

    timeout = aiohttp.ClientTimeout(
        total=30  # Reduced timeout
    )

    async with aiohttp.ClientSession(
        headers=HEADERS,
        connector=connector,
        timeout=timeout
    ) as session:

        # Get initial cookies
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
            return_exceptions=True  # Continue even if some fail
        )

        # Filter out exceptions
        return [r for r in result if isinstance(r, pd.DataFrame)]
