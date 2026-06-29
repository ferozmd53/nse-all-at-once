# nselocaldb/symbols.py - COMPLETE UPDATED FILE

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
        """Get F&O symbols from NSE"""
        url = "https://www.nseindia.com/api/equity-stockIndices?index=SECURITIES%20IN%20F%26O"
        
        data = symbols._request(url)
        
        if not data:
            return pd.DataFrame()
        
        try:
            symbols_list = [item["symbol"] for item in data.get("data", [])]
            return pd.DataFrame({"symbol": sorted(list(set(symbols_list)))})
        except:
            # Fallback: Get from pre-open data
            url = "https://www.nseindia.com/api/market-data-pre-open"
            data = symbols._request(url, params={"key": "FO"})
            
            if not data:
                return pd.DataFrame()
            
            result = []
            for item in data.get("data", []):
                try:
                    result.append(item["metadata"]["symbol"])
                except:
                    pass
            
            return pd.DataFrame({"symbol": sorted(list(set(result)))})

    @staticmethod
    def fno():
        """Alias for fo()"""
        return symbols.fo()

    @staticmethod
    def all():
        """Get all symbols"""
        url = "https://www.nseindia.com/api/equity-stockIndices?index=ALL"
        
        data = symbols._request(url)
        
        if not data:
            return pd.DataFrame()
        
        try:
            symbols_list = [item["symbol"] for item in data.get("data", [])]
            return pd.DataFrame({"symbol": sorted(list(set(symbols_list)))})
        except:
            # Fallback: Get from pre-open data
            url = "https://www.nseindia.com/api/market-data-pre-open"
            data = symbols._request(url, params={"key": "ALL"})
            
            if not data:
                return pd.DataFrame()
            
            result = []
            for item in data.get("data", []):
                try:
                    result.append(item["metadata"]["symbol"])
                except:
                    pass
            
            return pd.DataFrame({"symbol": sorted(list(set(result)))})

    @staticmethod
    def nifty50():
        """Get Nifty 50 symbols"""
        url = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"
        
        try:
            df = pd.read_csv(url)
            return pd.DataFrame({"symbol": sorted(df["Symbol"].tolist())})
        except:
            # Fallback: Hardcoded Nifty 50 symbols
            nifty50_symbols = [
                "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK",
                "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "KOTAKBANK",
                "BAJFINANCE", "LT", "WIPRO", "HCLTECH", "ASIANPAINT",
                "MARUTI", "SUNPHARMA", "TITAN", "AXISBANK", "ULTRACEMCO",
                "NTPC", "M&M", "ONGC", "POWERGRID", "NESTLEIND",
                "TATASTEEL", "JSWSTEEL", "HDFC", "BAJAJFINSV", "ADANIPORTS",
                "TECHM", "INDUSINDBK", "GRASIM", "BRITANNIA", "HDFCLIFE",
                "SBILIFE", "DRREDDY", "BAJAJ-AUTO", "COALINDIA", "TATAMOTORS",
                "EICHERMOT", "UPL", "DIVISLAB", "SHREECEM", "HINDALCO",
                "APOLLOHOSP", "BPCL", "SBICARD", "TATACONSUM", "HEROMOTOCO"
            ]
            return pd.DataFrame({"symbol": sorted(nifty50_symbols)})

    @staticmethod
    def banknifty():
        """Get Bank Nifty symbols"""
        url = "https://archives.nseindia.com/content/indices/ind_niftybanklist.csv"
        
        try:
            df = pd.read_csv(url)
            return pd.DataFrame({"symbol": sorted(df["Symbol"].tolist())})
        except:
            # Fallback: Hardcoded Bank Nifty symbols
            banknifty_symbols = [
                "AXISBANK", "BANDHANBNK", "BANKBARODA", "FEDERALBNK", "HDFCBANK",
                "ICICIBANK", "IDFCFIRSTB", "INDUSINDBK", "KOTAKBANK", "PNB",
                "SBIN", "YESBANK"
            ]
            return pd.DataFrame({"symbol": sorted(banknifty_symbols)})

    @staticmethod
    def nifty500():
        """Get Nifty 500 symbols"""
        url = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
        
        try:
            df = pd.read_csv(url)
            return pd.DataFrame({"symbol": sorted(df["Symbol"].tolist())})
        except:
            # Fallback: Try alternative URL
            url = "https://www.nseindia.com/api/equity-stockIndices?index=NIFTY%20500"
            data = symbols._request(url)
            
            if not data:
                return pd.DataFrame()
            
            try:
                symbols_list = [item["symbol"] for item in data.get("data", [])]
                return pd.DataFrame({"symbol": sorted(list(set(symbols_list)))})
            except:
                return pd.DataFrame()

    @staticmethod
    def get_all_indices():
        """Get symbols from all indices"""
        return {
            "nifty50": symbols.nifty50()["symbol"].tolist(),
            "banknifty": symbols.banknifty()["symbol"].tolist(),
            "fo": symbols.fo()["symbol"].tolist(),
            "nifty500": symbols.nifty500()["symbol"].tolist(),
            "all": symbols.all()["symbol"].tolist()
        }
