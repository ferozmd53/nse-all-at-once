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

        try:
            return response.json()

        except:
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

        for item in data["data"]:

            try:

                result.append(
                    item["metadata"]["symbol"]
                )

            except:
                pass

        return pd.DataFrame({
            "symbol": sorted(list(set(result)))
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

        for item in data["data"]:

            try:

                result.append(
                    item["metadata"]["symbol"]
                )

            except:
                pass

        return pd.DataFrame({
            "symbol": sorted(list(set(result)))
        })

    @staticmethod
    def nifty50():

        url = (
            "https://www.nseindia.com/api/"
            "equity-stockIndices"
        )

        data = symbols._request(
            url,
            params={"index": "NIFTY 50"}
        )

        if not data:
            return pd.DataFrame()

        result = []

        for item in data["data"]:

            if "symbol" in item:

                result.append(
                    item["symbol"]
                )

        return pd.DataFrame({
            "symbol": sorted(list(set(result)))
        })

    @staticmethod
    def banknifty():

        url = (
            "https://www.nseindia.com/api/"
            "equity-stockIndices"
        )

        data = symbols._request(
            url,
            params={"index": "NIFTY BANK"}
        )

        if not data:
            return pd.DataFrame()

        result = []

        for item in data["data"]:

            if "symbol" in item:

                result.append(
                    item["symbol"]
                )

        return pd.DataFrame({
            "symbol": sorted(list(set(result)))
        })
