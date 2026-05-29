import aiohttp
import asyncio
import pandas as pd

from .utils import HEADERS
from .database import create_database


async def fetch_symbol(
    session,
    symbol,
    start,
    end,
    semaphore,
    con
):

    url = (
        "https://www.nseindia.com/api/"
        "historicalOR/"
        "generateSecurityWiseHistoricalData"
        f"?from={start}"
        f"&to={end}"
        f"&symbol={symbol}"
        "&type=priceVolumeDeliverable"
        "&series=ALL"
    )

    async with semaphore:

        try:

            async with session.get(
                url,
                headers=HEADERS,
                timeout=60
            ) as response:

                data = await response.json()

                if "data" not in data:
                    return pd.DataFrame()

                df = pd.DataFrame(data["data"])

                if df.empty:
                    return df

                df["symbol"] = symbol

                df = df.rename(columns={
                    "CH_TIMESTAMP": "date",
                    "CH_OPENING_PRICE": "open",
                    "CH_TRADE_HIGH_PRICE": "high",
                    "CH_TRADE_LOW_PRICE": "low",
                    "CH_CLOSING_PRICE": "close",
                    "CH_TOT_TRADED_QTY": "volume",
                    "COP_DELIV_QTY": "deliverable",
                    "COP_DELIV_PERC": "percent_deliverable"
                })

                keep = [
                    "symbol",
                    "date",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "deliverable",
                    "percent_deliverable"
                ]

                df = df[keep]

                con.append("candles", df)

                print(symbol, "DONE")

                return df

        except Exception as e:
            print(symbol, e)
            return pd.DataFrame()


async def download_historical(
    symbols,
    start,
    end,
    db_name="market.duckdb",
    workers=20
):

    con = create_database(db_name)

    semaphore = asyncio.Semaphore(workers)

    connector = aiohttp.TCPConnector(limit=workers)

    async with aiohttp.ClientSession(
        connector=connector
    ) as session:

        tasks = [
            fetch_symbol(
                session,
                symbol,
                start,
                end,
                semaphore,
                con
            )
            for symbol in symbols
        ]

        result = await asyncio.gather(*tasks)

    return result
