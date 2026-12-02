import requests
import pandas as pd
import time

from .utils import HEADERS


class symbols:

    @staticmethod
    def _request(url, params=None):

        session = requests.Session()

        session.get(
            "https://www.nseindia.com",
            headers=HEADERS,
            timeout=30
        )

        time.sleep(0.5)

        response = session.get(
            url,
            headers=HEADERS,
            params=params,
            timeout=30
        )
        response.raise_for_status()

        try:
            return response.json()

        except ValueError:
            return {}

    @staticmethod
    def fo():

        url = (
            "https://www.nseindia.com/api/"
            "market-data-pre-open"
        )

        data = symbols._request(
            url,
            params={"key": "FO"}
        )

        if not data:
            return pd.DataFrame()

        result = []

        for item in data.get("data", []):

            try:
                result.append(item["metadata"]["symbol"])
            except (KeyError, TypeError):
                pass

        return pd.DataFrame({
            "symbol": sorted(set(result))
        })

    @staticmethod
    def all():

        url = (
            "https://www.nseindia.com/api/"
            "market-data-pre-open"
        )

        data = symbols._request(
            url,
            params={"key": "ALL"}
        )

        if not data:
            return pd.DataFrame()

        result = []

        for item in data.get("data", []):

            try:
                result.append(item["metadata"]["symbol"])
            except (KeyError, TypeError):
                pass

        return pd.DataFrame({
            "symbol": sorted(set(result))
        })

    @staticmethod
    def indices():

        """Return all NSE index names from the official allIndices API."""

        url = "https://www.nseindia.com/api/allIndices"
        data = symbols._request(url)

        if not data:
            return pd.DataFrame(columns=["symbol"])

        rows = data.get("data", []) if isinstance(data, dict) else []
        result = []

        for item in rows:
            if not isinstance(item, dict):
                continue

            # NSE allIndices normally provides the index name in "index".
            # Use indexSymbol if NSE supplies it in the response.
            value = (
                item.get("indexSymbol")
                or item.get("index")
                or item.get("indexName")
            )

            if value:
                result.append(str(value).strip())

        return pd.DataFrame({
            "symbol": sorted(set(x for x in result if x))
        })

    @staticmethod
    def nifty50():

        url = (
            "https://archives.nseindia.com/content/indices/"
            "ind_nifty50list.csv"
        )

        df = pd.read_csv(url)

        return pd.DataFrame({
            "symbol": sorted(df["Symbol"].tolist())
        })

    @staticmethod
    def banknifty():

        url = (
            "https://archives.nseindia.com/content/indices/"
            "ind_niftybanklist.csv"
        )

        df = pd.read_csv(url)

        return pd.DataFrame({
            "symbol": sorted(df["Symbol"].tolist())
        })

    @staticmethod
    def nifty500():

        url = (
            "https://archives.nseindia.com/content/indices/"
            "ind_nifty500list.csv"
        )

        df = pd.read_csv(url)

        return pd.DataFrame({
            "symbol": sorted(df["Symbol"].tolist())
        })
