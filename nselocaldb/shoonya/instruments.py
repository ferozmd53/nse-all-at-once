"""Resolve Shoonya exchange tokens for NSE symbols."""
def resolve_instrument(session, symbol, exchange="NSE"):
    requested = str(symbol).strip().upper()
    if not requested:
        raise ValueError("symbol cannot be blank")
    result = session.api.searchscrip(exchange, requested)
    if not isinstance(result, dict):
        raise RuntimeError(f"Shoonya searchscrip returned an unexpected response for {requested}")
    rows = result.get("values") or result.get("data") or []
    if not isinstance(rows, list):
        raise RuntimeError(f"Shoonya returned no instrument list for {requested}")
    exact = []
    for row in rows:
        tsym = str(row.get("tsym", "")).upper()
        if tsym == requested:
            exact.append(row)
        elif tsym == requested + "-EQ":
            exact.append(row)
    candidates = exact or rows
    if not candidates:
        raise LookupError(f"Shoonya instrument not found: {exchange}:{requested}")
    row = candidates[0]
    token = str(row.get("token", "")).strip()
    tsym = str(row.get("tsym", "")).strip()
    if not token or not tsym:
        raise RuntimeError(f"Shoonya instrument response is missing token/tsym: {row}")
    return {
        "exchange": exchange,
        "symbol": requested,
        "tradingsymbol": tsym,
        "token": token,
        "instrument": row,
    }
