import requests
from .utils import HEADERS

def get_symbols():
    session = requests.Session()

    session.get(
        "https://www.nseindia.com",
        headers=HEADERS,
        timeout=30
    )

    url = (
        "https://www.nseindia.com/api/"
        "market-data-pre-open?key=FO"
    )

    response = session.get(
        url,
        headers=HEADERS,
        timeout=30
    )

    data = response.json()

    symbols = []

    for item in data["data"]:
        try:
            symbols.append(
                item["metadata"]["symbol"]
            )
        except:
            pass

    return sorted(list(set(symbols)))
