import requests
import pandas as pd
import time

from .utils import HEADERS


class symbols:

    @staticmethod
    def _request(url, params=None, retries=3):
        """
        Request an NSE JSON endpoint with bounded retries.

        Homepage warm-up is best-effort: NSE can return 503 for the home page
        while a data endpoint is still reachable. Retry transient API errors
        with a short exponential delay and always close the HTTP session.
        """
        last_error = None

        with requests.Session() as session:
            try:
                session.get(
                    "https://www.nseindia.com",
                    headers=HEADERS,
                    timeout=15
                )
            except requests.RequestException:
                # Do not block the actual API request on a homepage failure.
                pass

            for attempt in range(max(1, int(retries))):
                try:
                    response = session.get(
                        url,
                        headers=HEADERS,
                        params=params,
                        timeout=30
                    )
                    if response.status_code in (403, 408, 425, 429, 500, 502, 503, 504):
                        response.raise_for_status()
                    response.raise_for_status()
                    payload = response.json()
                    return payload if isinstance(payload, dict) else {}
                except (requests.RequestException, ValueError) as exc:
                    last_error = exc
                    if attempt + 1 < max(1, int(retries)):
                        time.sleep(min(2 ** attempt, 4))

        if last_error is not None:
            raise last_error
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
