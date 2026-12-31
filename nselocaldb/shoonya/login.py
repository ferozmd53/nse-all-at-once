"""Shoonya jKey session. Never store credentials or jKeys in source control."""
from NorenRestApiPy.NorenApi import NorenApi

class ShoonyaSession:
    def __init__(self, host="https://trade.shoonya.com/NorenWClientWeb/", websocket="wss://trade.shoonya.com/NorenWSWeb/"):
        self.api = NorenApi(host=host, websocket=websocket)
        self.logged_in = False

    def login_with_jkey(self, user_id, password, jkey):
        if not all(str(x).strip() for x in (user_id, password, jkey)):
            raise ValueError("user_id, password and jKey are required")
        result = self.api.set_session(str(user_id), str(password), str(jkey))
        if isinstance(result, dict) and str(result.get("stat", "")).lower() in ("not_ok", "not ok"):
            raise RuntimeError(result.get("emsg", "Shoonya login rejected"))
        self.logged_in = True
        return result

    def require_login(self):
        if not self.logged_in:
            raise RuntimeError("Login with jKey before using Shoonya.")
        return self.api
