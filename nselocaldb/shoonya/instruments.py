"""Shoonya instrument master loader and token lookup."""
from io import BytesIO
from pathlib import Path
import pandas as pd
import requests

SUPPORTED_EXCHANGES = ("NSE", "BSE", "NFO", "BFO", "CDS", "MCX")
INDEX_TOKENS = {"NSE":{"NIFTY":"26000","BANKNIFTY":"26009","FINNIFTY":"26037","MIDCPNIFTY":"26074","INDIAVIX":"26017"},
                "BSE":{"SENSEX":"1","SENSEX50":"47","BANKEX":"12"}}

class InstrumentMaster:
    def __init__(self, cache_dir=None, timeout=30):
        self.cache_dir = Path(cache_dir) if cache_dir else Path.cwd() / "Shoonya_Instrument"
        self.timeout, self.frames = timeout, {}

    @staticmethod
    def _column(frame, *names):
        cols = {str(c).strip().lower(): c for c in frame.columns}
        return next((cols[n.lower()] for n in names if n.lower() in cols), None)

    def load(self, exchanges=SUPPORTED_EXCHANGES, force_refresh=False):
        self.cache_dir.mkdir(parents=True, exist_ok=True); loaded=[]
        for exch in exchanges:
            exch=str(exch).upper().strip()
            if exch not in SUPPORTED_EXCHANGES: continue
            cache=self.cache_dir / f"{exch}_symbols.csv"; frame=None
            if cache.exists() and not force_refresh:
                try: frame=pd.read_csv(cache, low_memory=False)
                except Exception: frame=None
            if frame is None or frame.empty or force_refresh:
                response=requests.get(f"https://api.shoonya.com/{exch}_symbols.txt.zip", timeout=self.timeout)
                response.raise_for_status()
                frame=pd.read_csv(BytesIO(response.content), compression="zip", low_memory=False)
                if frame.empty: raise ValueError(f"Empty {exch} instrument master")
                frame.to_csv(cache,index=False)
            self.frames[exch]=frame; loaded.append(exch)
        return loaded

    def get_instrument(self, exchange, trading_symbol):
        exch,sym=str(exchange).upper().strip(),str(trading_symbol).upper().strip()
        if exch not in SUPPORTED_EXCHANGES or not sym: return None
        if sym in INDEX_TOKENS.get(exch,{}):
            return {"Exchange":exch,"Token":INDEX_TOKENS[exch][sym],"TradingSymbol":sym}
        frame=self.frames.get(exch)
        if frame is None or frame.empty: return None
        col=self._column(frame,"TradingSymbol","tsym","tradingsymbol")
        if col is None: return None
        rows=frame[frame[col].astype(str).str.upper()==sym]
        return None if rows.empty else rows.iloc[0].to_dict()

    def get_token(self, exchange, trading_symbol, api=None):
        row=self.get_instrument(exchange,trading_symbol)
        if row:
            col=self._column(pd.DataFrame([row]),"Token","token")
            if col and row.get(col) is not None: return str(row[col]).strip()
        if api is not None:
            result=api.searchscrip(exchange=str(exchange).upper(),searchtext=str(trading_symbol).upper())
            wanted=str(trading_symbol).upper().strip()
            for item in (result or {}).get("values") or []:
                if str(item.get("tsym","")).upper().strip()==wanted and item.get("token"):
                    return str(item["token"])
        return None
