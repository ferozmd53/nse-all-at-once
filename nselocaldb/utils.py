# nselocaldb/utils.py - NEW FILE

import pandas as pd

HEADERS = {
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36",
    "accept-language": "en-US,en;q=0.9",
    "accept": "application/json,text/plain,*/*"
}

def combine_results(result):
    """Combine multiple dataframes into one"""
    valid_dfs = [df for df in result if not df.empty]
    if valid_dfs:
        return pd.concat(valid_dfs, ignore_index=True)
    return pd.DataFrame()

def clean_symbol(symbol):
    """Clean symbol name"""
    return symbol.strip().upper()

def validate_date(date_str):
    """Validate date format DD-MM-YYYY"""
    import re
    pattern = r'^\d{2}-\d{2}-\d{4}$'
    return bool(re.match(pattern, date_str))
