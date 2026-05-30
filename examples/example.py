#pip uninstall nselocaldb -y
#pip install --upgrade git+https://github.com/ferozmd53/nse-all-at-once.git
##from nselocaldb import symbols
##print(symbols.fo())
##print(symbols.nifty50())
##print(symbols.banknifty())
##print(symbols.all())
##print(symbols.nifty500())

from nselocaldb import symbols
from nselocaldb.historical import download_historical
import asyncio
import pandas as pd
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', None)
pd.set_option('display.max_colwidth', None)


#symbols_df = symbols.fo()
symbols_df = symbols.nifty50()
# convert dataframe -> list
syms = symbols_df["symbol"].tolist()

#print("TOTAL SYMBOLS:", len(syms))

result = asyncio.run(
    download_historical(
        symbols=syms,
        start="20-05-2026",
        end="29-05-2026"
    )
)

# remove empty dataframes
result = [
    df for df in result
    if not df.empty
]

# combine all
final_df = pd.concat(
    result,
    ignore_index=True
)
print(final_df)

