import requests

from .utils import HEADERS


class symbols:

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
    def fo():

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

        result = []

        for item in data["data"]:

            try:
                result.append(
                    item["metadata"]["symbol"]
                )

            except:
                pass

        return sorted(list(set(result)))
