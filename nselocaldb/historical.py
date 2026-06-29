import asyncio
import aiohttp
import pandas as pd


HEADERS = {
    "user-agent":
    (
        "Mozilla/5.0 "
        "(Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/137.0.0.0 Safari/537.36"
    ),

    "accept-language": "en-US,en;q=0.9",
    "accept": "application/json,text/plain,*/*"
}


async def fetch_symbol(
    session,
    symbol,
    start,
    end
):

    url = (
        "https://www.nseindia.com/api/"
        "historicalOR/generateSecurityWiseHistoricalData"
    )

    params = {
        "from": start,
        "to": end,
        "symbol": symbol,
        "type": "priceVolumeDeliverable",
        "series": "ALL"
    }

    try:

        async with session.get(
            url,
            params=params
        ) as response:

            data = await response.json()

            rows = data.get("data", [])

            if not rows:

                return pd.DataFrame()

            df = pd.DataFrame(rows)

            # clean column names
            df = df.rename(columns={

                "CH_SYMBOL": "symbol",
                "CH_SERIES": "series",
                "mTIMESTAMP": "date",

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

            # keep only clean columns
            df = df[[
                "symbol",
                "series",
                "date",
                "open",
                "high",
                "low",
                "close",
                "ltp",
                "prev_close",
                "volume",
                "value",
                "deliverable",
                "deliverable_percent",
                "vwap",
                "trades"
            ]]



            return df

    except Exception:

        return pd.DataFrame()


async def download_historical(
    symbols,
    start,
    end
):

    connector = aiohttp.TCPConnector(
        limit=25
    )

    timeout = aiohttp.ClientTimeout(
        total=60
    )

    async with aiohttp.ClientSession(
        headers=HEADERS,
        connector=connector,
        timeout=timeout
    ) as session:

        # get NSE cookies first
        await session.get(
            "https://www.nseindia.com"
        )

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
            *tasks
        )

        return result


# ========== NEW FUNCTION ADDED ==========

def combine_historical_data(result):
    """
    Combine multiple dataframes from download_historical into one dataframe
    
    Args:
        result: List of dataframes from download_historical()
    
    Returns:
        Combined pandas DataFrame
    
    Example:
        >>> import asyncio
        >>> from nselocaldb import symbols
        >>> from nselocaldb.historical import download_historical, combine_historical_data
        >>> 
        >>> syms = symbols.fo()["symbol"].tolist()[:10]
        >>> result = asyncio.run(download_historical(syms, "20-06-2026", "29-06-2026"))
        >>> df = combine_historical_data(result)
        >>> print(df)
    """
    valid_dfs = [df for df in result if not df.empty]
    
    if valid_dfs:
        return pd.concat(valid_dfs, ignore_index=True)
    else:
        return pd.DataFrame()
