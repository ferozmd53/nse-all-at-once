from nselocaldb import symbols
from nselocaldb.historical import download_historical, get_hist_data
import asyncio
import pandas as pd
from datetime import date

print("="*60)
print("NSE Data Fetcher Examples")
print("="*60)

# Example 1: Using async function for multiple symbols
print("\n1. Async download for multiple symbols:")
print("-"*60)
syms = symbols.fo()["symbol"].tolist()[:10]
print(f"Symbols: {syms}")

result = asyncio.run(
    download_historical(
        symbols=syms,
        start="20-06-2026",
        end="29-06-2026"
    )
)

final_df = pd.concat([df for df in result if not df.empty], ignore_index=True)
print(f"\nFetched {len(final_df)} rows of data")
print(f"Columns: {final_df.columns.tolist()}")
print("\nFirst 5 rows:")
print(final_df.head())

# Example 2: Using synchronous function for single symbol
print("\n2. Synchronous download for single symbol:")
print("-"*60)
df_single = get_hist_data(
    symbol="SBIN",
    from_date=date(2024, 1, 1),
    to_date=date(2024, 12, 31)
)

print(f"\nFetched {len(df_single)} rows of data")
print(f"Columns: {df_single.columns.tolist()}")
print("\nFirst 5 rows:")
print(df_single.head())

# Example 3: Get data for a specific stock
print("\n3. Get specific stock data:")
print("-"*60)
df_reliance = get_hist_data(
    symbol="RELIANCE",
    from_date=date(2024, 1, 1),
    to_date=date(2024, 12, 31)
)
print(f"\nFetched {len(df_reliance)} rows for RELIANCE")
print(f"Date range: {df_reliance['mTIMESTAMP'].iloc[0]} to {df_reliance['mTIMESTAMP'].iloc[-1]}")
print(f"Close range: {df_reliance['CLOSE'].min():.2f} to {df_reliance['CLOSE'].max():.2f}")

print("\n✅ All examples completed successfully!")
