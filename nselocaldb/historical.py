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

            df["symbol"] = symbol

            print(symbol, "DONE")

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
