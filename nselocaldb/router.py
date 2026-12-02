import asyncio

from .historical import (
    download_historical as download_stock_historical,
    download_index_historical,
)
from .symbols import symbols as symbol_lists


def _is_index_name(value, known_indices):
    """Identify an NSE index name using the official NSE index list."""
    name = str(value).strip()
    return name.casefold() in known_indices


async def download_historical(
    symbols,
    start,
    end,
    extra_days=10,
    max_concurrent=50,
    verbose=False,
):
    """
    Automatically download NSE history for stock symbols, index names, or both.

    Stock symbols are sent to the stock-history endpoint.
    Index names are sent to the index-history endpoint.

    The returned list follows the same order as the input symbols.
    """
    if isinstance(symbols, str):
        symbols = [symbols]
    else:
        symbols = list(symbols)

    if not symbols:
        return []

    # Get current NSE index names so classification follows NSE's own list.
    try:
        index_df = symbol_lists.indices()
        known_indices = {
            str(value).strip().casefold()
            for value in index_df.get("symbol", [])
            if str(value).strip()
        }
    except Exception:
        known_indices = set()

    # Fallback for common index names if NSE's symbol list is unavailable.
    index_positions = []
    stock_positions = []
    for position, value in enumerate(symbols):
        name = str(value).strip()
        is_index = _is_index_name(name, known_indices)

        if not is_index:
            upper_name = name.upper()
            is_index = (
                upper_name.startswith("NIFTY ")
                or upper_name.startswith("NIFTY")
                or upper_name.startswith("SENSEX")
                or upper_name == "INDIA VIX"
            )

        if is_index:
            index_positions.append(position)
        else:
            stock_positions.append(position)

    output = [None] * len(symbols)

    async def download_stocks():
        if not stock_positions:
            return
        requested = [symbols[i] for i in stock_positions]
        frames = await download_stock_historical(
            symbols=requested,
            start=start,
            end=end,
            extra_days=extra_days,
            max_concurrent=max_concurrent,
            verbose=verbose,
        )
        for position, frame in zip(stock_positions, frames):
            output[position] = frame

    async def download_indices():
        if not index_positions:
            return
        requested = [symbols[i] for i in index_positions]
        frames = await download_index_historical(
            indices=requested,
            start=start,
            end=end,
            max_concurrent=min(max_concurrent, 20),
            verbose=verbose,
        )
        for position, frame in zip(index_positions, frames):
            output[position] = frame

    await asyncio.gather(download_stocks(), download_indices())

    # Keep the result shape consistent: one DataFrame per requested item.
    import pandas as pd

    return [
        frame if frame is not None else pd.DataFrame()
        for frame in output
    ]
