import requests

from .utils import HEADERS


class symbols:

@staticmethod
def _get(url):

    session = requests.Session()

    session.get(
        "https://www.nseindia.com",
        headers=HEADERS,
        timeout=30
    )

    response = session.get(
        url,
        headers=HEADERS,
        timeout=30
    )

    try:
        return response.json()

    except Exception:

        print("NSE BLOCKED OR INVALID RESPONSE")

        print(response.text[:500])

        return {}

    @staticmethod
    def fo():

        url = (
            "https://www.nseindia.com/api/"
            "market-data-pre-open?key=FO"
        )

        data = symbols._get(url)

        result = []

        for item in data["data"]:

            try:
                result.append(
                    item["metadata"]["symbol"]
                )
            except:
                pass

        return sorted(list(set(result)))

    @staticmethod
    def all():

        url = (
            "https://www.nseindia.com/api/"
            "market-data-pre-open?key=ALL"
        )

        data = symbols._get(url)

        result = []

        for item in data["data"]:

            try:
                result.append(
                    item["metadata"]["symbol"]
                )
            except:
                pass

        return sorted(list(set(result)))

@staticmethod
def nifty50():

    url = (
        "https://www.nseindia.com/api/"
        "equity-stockIndices"
    )

    params = {
        "index": "NIFTY 50"
    }

    session = requests.Session()

    session.get(
        "https://www.nseindia.com",
        headers=HEADERS,
        timeout=30
    )

    response = session.get(
        url,
        headers=HEADERS,
        params=params,
        timeout=30
    )

    data = response.json()

    result = []

    for item in data["data"]:

        if "symbol" in item:

            result.append(
                item["symbol"]
            )

    return sorted(list(set(result)))

    @staticmethod
    def banknifty():

        url = (
            "https://www.nseindia.com/api/"
            "equity-stockIndices?index=NIFTY%20BANK"
        )

        data = symbols._get(url)

        result = []

        for item in data["data"]:

            if "symbol" in item:

                result.append(
                    item["symbol"]
                )

        return sorted(list(set(result)))

    @staticmethod
    def nifty500():

        url = (
            "https://www.nseindia.com/api/"
            "equity-stockIndices?index=NIFTY%20500"
        )

        data = symbols._get(url)

        result = []

        for item in data["data"]:

            if "symbol" in item:

                result.append(
                    item["symbol"]
                )

        return sorted(list(set(result)))
