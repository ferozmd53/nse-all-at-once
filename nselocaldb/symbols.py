# nselocaldb/symbols.py - COMPLETE WORKING FILE

import requests
import pandas as pd
import time

HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "accept-language": "en-US,en;q=0.9",
    "accept": "application/json,text/plain,*/*"
}

class symbols:

    @staticmethod
    def _request(url, params=None):
        session = requests.Session()
        session.get("https://www.nseindia.com", headers=HEADERS, timeout=30)
        time.sleep(0.5)
        response = session.get(url, headers=HEADERS, params=params, timeout=30)
        try:
            return response.json()
        except:
            return {}

    @staticmethod
    def fo():
        """Get F&O symbols"""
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
        
        return pd.DataFrame({
            "symbol": sorted(list(set(result)))
        })

    @staticmethod
    def fno():
        """Alias for fo()"""
        return symbols.fo()

    @staticmethod
    def all():
        """Get all symbols"""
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
        
        return pd.DataFrame({
            "symbol": sorted(list(set(result)))
        })

    @staticmethod
    def nifty50():
        """Get Nifty 50 symbols"""
        try:
            url = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"
            df = pd.read_csv(url)
            return pd.DataFrame({
                "symbol": sorted(df["Symbol"].tolist())
            })
        except Exception as e:
            print(f"Error fetching Nifty 50: {e}")
            return pd.DataFrame()

    @staticmethod
    def banknifty():
        """Get Bank Nifty symbols"""
        try:
            url = "https://archives.nseindia.com/content/indices/ind_niftybanklist.csv"
            df = pd.read_csv(url)
            return pd.DataFrame({
                "symbol": sorted(df["Symbol"].tolist())
            })
        except Exception as e:
            print(f"Error fetching Bank Nifty: {e}")
            return pd.DataFrame()

    @staticmethod
    def nifty500():
        """Get Nifty 500 symbols"""
        try:
            url = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
            df = pd.read_csv(url)
            return pd.DataFrame({
                "symbol": sorted(df["Symbol"].tolist())
            })
        except Exception as e:
            print(f"Error fetching Nifty 500: {e}")
            return pd.DataFrame()
