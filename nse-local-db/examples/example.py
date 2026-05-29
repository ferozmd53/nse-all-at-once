from nselocaldb import get_symbols
from nselocaldb.historical import download_historical

import asyncio

symbols = get_symbols()

print("TOTAL SYMBOLS:", len(symbols))

result = asyncio.run(
    download_historical(
        symbols=symbols[:10],
        start="22-05-2026",
        end="29-05-2026"
    )
)

print(result[0].head())
