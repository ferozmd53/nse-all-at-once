from .symbols import get_symbols
from .historical import download_historical

import asyncio


def update_database(start, end):

    symbols = get_symbols()

    return asyncio.run(
        download_historical(
            symbols=symbols,
            start=start,
            end=end
        )
    )
