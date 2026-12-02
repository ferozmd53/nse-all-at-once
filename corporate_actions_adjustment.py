r"""
NSE CORPORATE ACTION ADJUSTMENT ENGINE
======================================
Reads corporate_actions_report.csv from corporate_actions_checker.py.
Creates separate verified-action and adjustment-factor CSV files.
Optionally applies bonus/split factors to a separate OHLC CSV.

Only explicit bonus ratios (e.g. 1:1, 1:3) and explicit face-value
split/consolidation ratios are automated. Dividends, rights, mergers,
demergers and unclear records are not adjusted.

Run:
  C:\Python313\python.exe corporate_actions_adjustment.py
  C:\Python313\python.exe corporate_actions_adjustment.py --ohlc-file historical.csv

OHLC input columns required: symbol,date,open,high,low,close.
Original input values and the NSE SQLite cache are never modified.
"""
import argparse
import re
import sys
from pathlib import Path
import pandas as pd

PRICE_COLUMNS = ("open", "high", "low", "close")


def txt(value):
    return "" if value is None or pd.isna(value) else str(value).strip()


def parsed_date(value):
    return pd.to_datetime(txt(value), dayfirst=True, errors="coerce")


def bonus_factor(purpose):
    m = re.search(r"\bbonus\s*[-:]?\s*(\d+)\s*[:/]\s*(\d+)\b", purpose, re.I)
    if not m:
        return None, "", "BONUS_RATIO_NOT_FOUND"
    bonus, existing = int(m.group(1)), int(m.group(2))
    if bonus <= 0 or existing <= 0:
        return None, "", "INVALID_BONUS_RATIO"
    return existing / (existing + bonus), f"{bonus}:{existing}", "PARSED"


def face_factor(purpose):
    patterns = [
        r"from\s*(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s*share\s*)?to\s*(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)",
        r"split\s*(?:of\s*)?(?:fv\s*)?(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s*share\s*)?to\s*(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)",
        r"(?:fv\s*)?(?:rs\.?|re\.?|₹)\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s*share\s*)?to\s*(?:rs\.?|re\.?|₹)\s*(\d+(?:\.\d+)?)",
    ]
    for pattern in patterns:
        m = re.search(pattern, purpose, re.I)
        if m:
            old, new = float(m.group(1)), float(m.group(2))
            if old > 0 and new > 0:
                return new / old, f"{old:g} to {new:g}", "PARSED"
            return None, "", "INVALID_FACE_VALUE"
    return None, "", "FACE_VALUE_RATIO_NOT_FOUND"


def extract_components(row):
    purpose = txt(row.get("purpose"))
    action_type = txt(row.get("action_type")).upper()
    out = []

    # One NSE purpose may describe a bonus and a split together.
    if re.search(r"\bbonus\b", purpose, re.I):
        factor, ratio, status = bonus_factor(purpose)
        out.append(("BONUS", ratio, factor, status))

    if (re.search(r"split|sub[ -]?division|subdivision|consolidat|reverse\s*split", purpose, re.I)
            or action_type in {"STOCK_SPLIT", "CONSOLIDATION"}):
        factor, ratio, status = face_factor(purpose)
        kind = "CONSOLIDATION" if action_type == "CONSOLIDATION" or (factor is not None and factor > 1) else "STOCK_SPLIT"
        out.append((kind, ratio, factor, status))

    if not out and action_type in {"BONUS", "STOCK_SPLIT", "CONSOLIDATION"}:
        out.append((action_type, "", None, "PURPOSE_NOT_PARSED"))
    return out


def load_actions(report):
    df = pd.read_csv(report, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    required = {"symbol", "ex_date", "action_type", "purpose"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError("Report missing columns: " + ", ".join(sorted(missing)))

    rows = []
    for _, source in df.iterrows():
        symbol = txt(source.get("symbol")).upper()
        ex_date = parsed_date(source.get("ex_date"))
        if not symbol or pd.isna(ex_date):
            continue
        purpose = txt(source.get("purpose"))
        for kind, ratio, factor, status in extract_components(source):
            rows.append({
                "symbol": symbol,
                "ex_date": ex_date.strftime("%Y-%m-%d"),
                "company": txt(source.get("company")),
                "component_type": kind,
                "ratio": ratio,
                "price_factor": factor,
                "parse_status": status,
                "purpose": purpose,
                "source_action_type": txt(source.get("action_type")),
            })
    columns = ["symbol", "ex_date", "company", "component_type", "ratio",
               "price_factor", "parse_status", "purpose", "source_action_type"]
    actions = pd.DataFrame(rows, columns=columns)
    if not actions.empty:
        actions = actions.drop_duplicates(
            subset=["symbol", "ex_date", "component_type", "ratio", "price_factor", "purpose"]
        ).sort_values(["symbol", "ex_date", "component_type"]).reset_index(drop=True)
    return actions


def make_factors(actions):
    usable = actions[
        actions["parse_status"].eq("PARSED") & actions["price_factor"].notna()
    ].copy()
    columns = ["symbol", "ex_date", "event_factor",
               "cumulative_factor_for_earlier_candles", "components"]
    if usable.empty:
        return pd.DataFrame(columns=columns)

    usable["price_factor"] = pd.to_numeric(usable["price_factor"], errors="coerce")
    events = []
    for (symbol, ex_date), group in usable.groupby(["symbol", "ex_date"], sort=True):
        events.append({
            "symbol": symbol,
            "ex_date": ex_date,
            "event_factor": float(group["price_factor"].prod()),
            "components": "; ".join(
                f"{r.component_type} {r.ratio} (factor {float(r.price_factor):.10g})"
                for r in group.itertuples()
            ),
        })
    factors = pd.DataFrame(events).sort_values(["symbol", "ex_date"]).reset_index(drop=True)
    factors["cumulative_factor_for_earlier_candles"] = 1.0
    for _, indexes in factors.groupby("symbol").groups.items():
        running = 1.0
        for index in reversed(list(indexes)):
            running *= float(factors.at[index, "event_factor"])
            factors.at[index, "cumulative_factor_for_earlier_candles"] = running
    return factors[columns]


def adjust_ohlc(input_file, factors_file, output_file):
    candles = pd.read_csv(input_file, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    required = {"symbol", "date", *PRICE_COLUMNS}
    missing = required - set(candles.columns)
    if missing:
        raise ValueError("OHLC CSV missing columns: " + ", ".join(sorted(missing)))

    factors = pd.read_csv(factors_file, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    events = {}
    for row in factors.itertuples(index=False):
        events.setdefault(row.symbol.upper(), []).append(
            (pd.to_datetime(row.ex_date), float(row.event_factor))
        )

    dates = pd.to_datetime(candles["date"], dayfirst=True, errors="coerce")
    symbols = candles["symbol"].astype(str).str.strip().str.upper()
    multipliers = []
    for symbol, candle_date in zip(symbols, dates):
        factor = 1.0
        if not pd.isna(candle_date):
            for ex_date, event_factor in events.get(symbol, []):
                # The ex-date candle is already on the post-action price basis.
                if candle_date < ex_date:
                    factor *= event_factor
        multipliers.append(factor)

    candles["adjustment_factor"] = multipliers
    for column in PRICE_COLUMNS:
        values = pd.to_numeric(
            candles[column].astype(str).str.replace(",", "", regex=False),
            errors="coerce"
        )
        candles[f"adjusted_{column}"] = values * pd.Series(multipliers, index=candles.index)
    candles.to_csv(output_file, index=False, encoding="utf-8-sig")
    return len(candles)


def main():
    parser = argparse.ArgumentParser(
        description="Create separate NSE bonus/split adjusted OHLC files."
    )
    parser.add_argument("--report", default="corporate_actions_report.csv")
    parser.add_argument("--ohlc-file", help="Optional CSV with symbol,date,open,high,low,close")
    parser.add_argument("--output-dir", default=".")
    args = parser.parse_args()

    report = Path(args.report)
    outdir = Path(args.output_dir)
    if not report.exists():
        print(f"[ERROR] Report not found: {report.resolve()}")
        print("Run corporate_actions_checker.py first or pass --report.")
        return 1
    outdir.mkdir(parents=True, exist_ok=True)

    try:
        actions = load_actions(report)
        verified_path = outdir / "corporate_actions_verified.csv"
        factors_path = outdir / "corporate_actions_factors.csv"
        actions.to_csv(verified_path, index=False, encoding="utf-8-sig")
        factors = make_factors(actions)
        factors.to_csv(factors_path, index=False, encoding="utf-8-sig")

        parsed = int(actions["parse_status"].eq("PARSED").sum()) if not actions.empty else 0
        review = len(actions) - parsed
        print(f"[ACTIONS] Candidate components: {len(actions)}")
        print(f"[ACTIONS] Parsed automatically: {parsed}")
        print(f"[ACTIONS] Manual review required: {review}")
        print(f"[EVENTS] Combined symbol/ex-date factors: {len(factors)}")
        print(f"[CSV] {verified_path.resolve()}")
        print(f"[CSV] {factors_path.resolve()}")

        example = factors[(factors.symbol == "360ONE") & (factors.ex_date == "2023-03-02")]
        if not example.empty:
            value = float(example.iloc[0]["event_factor"])
            print(f"[CHECK] 360ONE 02-Mar-2023 event factor: {value:.6f} (expected 0.250000)")

        if args.ohlc_file:
            source = Path(args.ohlc_file)
            if not source.exists():
                print(f"[ERROR] OHLC file not found: {source.resolve()}")
                return 1
            destination = outdir / "adjusted_ohlc.csv"
            count = adjust_ohlc(source, factors_path, destination)
            print(f"[OHLC] Rows written: {count}")
            print(f"[CSV] {destination.resolve()}")
        else:
            print("[OHLC] Not generated. Add --ohlc-file when ready.")

        print("[SAFETY] Original OHLC and SQLite cache were not modified.")
        print("[SCOPE] Dividends, rights, mergers and demergers are not adjusted.")
        return 0
    except Exception as exc:
        print(f"[ERROR] {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
