# NSE Local DB

#pip uninstall nselocaldb -y

#pip install --upgrade git+https://github.com/ferozmd53/nse-all-at-once.git

from nselocaldb import symbols  # This is now the CLASS, not the module
from nselocaldb.historical import download_historical
import asyncio
import pandas as pd

# No more symbols.symbols!
syms = symbols.fo()["symbol"].tolist()[:10]  # ✅ WORKS!
print(syms)

result = asyncio.run(
    download_historical(
        symbols=syms,
        start="20-06-2026",
        end="29-06-2026"
    )
)

final_df = pd.concat([df for df in result if not df.empty], ignore_index=True)



