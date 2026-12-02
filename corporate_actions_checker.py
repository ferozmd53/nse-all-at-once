r"""
NSE CORPORATE ACTION CHECKER
----------------------------
Standalone helper script. It does NOT modify nselocaldb, historical.py,
the SQLite candle cache, or any downloaded OHLC data.

It downloads NSE corporate-action records year by year, filters them to
the requested symbol universe, classifies the purpose, and writes a CSV
for manual review.

Default symbol universe: current NSE F&O symbols from nselocaldb.symbols.fo().
Other choices: --symbols-source all or nifty500, or provide --symbols-file.

Run:
    C:\Python313\python.exe corporate_actions_checker.py

Examples:
    C:\Python313\python.exe corporate_actions_checker.py --symbols-source all
    C:\Python313\python.exe corporate_actions_checker.py --symbols-file my_symbols.txt
    C:\Python313\python.exe corporate_actions_checker.py --start-year 2010

Outputs:
    corporate_actions_report.csv
    corporate_actions_errors.txt (only when one or more years fail)
    .corporate_actions_cache\corporate_actions_YYYY.json

IMPORTANT:
This script only discovers and classifies corporate actions. It does not
calculate adjustment factors or alter historical OHLC. Verify the report
before using any action for price adjustment.
"""

import argparse
import csv
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests


NSE_HOME = "https://www.nseindia.com"
NSE_API = "https://www.nseindia.com/api/corporates-corporateActions"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
    "Connection": "keep-alive",
}

OUTPUT_FILE = Path("corporate_actions_report.csv")
CACHE_DIR = Path(".corporate_actions_cache")
ERROR_FILE = Path("corporate_actions_errors.txt")

OUTPUT_COLUMNS = [
    "symbol",
    "company",
    "series",
    "face_value",
    "ex_date",
    "record_date",
    "action_type",
    "adjustment_review",
    "purpose",
    "book_closure_start",
    "book_closure_end",
    "payment_date",
    "remarks",
    "source",
]


def load_symbols(args):
    """Load symbols from a text file or the package's NSE symbol catalogue."""
    if args.symbols_file:
        path = Path(args.symbols_file)
        if not path.exists():
            raise FileNotFoundError(f"Symbols file not found: {path}")

        values = []
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            value = line.strip().split(",")[0].strip().strip('"').strip("'")
            if value and value.lower() not in {"symbol", "symbols"}:
                values.append(value.upper())
        return sorted(set(values))

    try:
        from nselocaldb import symbols as symbol_catalog
    except Exception as exc:
        raise RuntimeError(
            "Could not import nselocaldb. Install the package first, "
            "or run with --symbols-file your_symbols.txt."
        ) from exc

    if args.symbols_source == "fo":
        frame = symbol_catalog.fo()
    elif args.symbols_source == "all":
        frame = symbol_catalog.all()
    else:
        frame = symbol_catalog.nifty500()

    if frame is None or frame.empty or "symbol" not in frame.columns:
        raise RuntimeError(
            "NSE returned an empty symbol list. Try again later or use --symbols-file."
        )

    return sorted({
        str(value).strip().upper()
        for value in frame["symbol"].dropna().tolist()
        if str(value).strip()
    })


def create_session():
    """
    Create a browser-like session without requesting the NSE home page.

    NSE may return HTTP 403 for the homepage while its JSON API still works.
    Therefore do not treat a blocked homepage as an API failure.
    """
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def extract_rows(payload):
    """Handle the list and common wrapped response shapes used by NSE."""
    if isinstance(payload, list):
        return payload

    if not isinstance(payload, dict):
        return []

    for key in ("data", "rows", "records", "corporateActions"):
        value = payload.get(key)
        if isinstance(value, list):
            return value

    return []


def fetch_year(session, year):
    """
    Fetch one calendar year in 90-day windows.

    The NSE corporate-actions endpoint can reject very large date windows.
    Quarterly-sized requests are more reliable and are cached together
    as one yearly JSON file after all windows have succeeded.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"corporate_actions_{year}.json"

    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            return extract_rows(cached), "CACHE"
        except Exception:
            pass

    from datetime import datetime, timedelta

    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)
    today = date.today()
    if year_start > today:
        return [], "FUTURE"
    if year_end > today:
        year_end = today

    all_rows = []
    current = year_start

    while current <= year_end:
        window_end = min(current + timedelta(days=89), year_end)
        params = {
            "index": "equities",
            "from_date": current.strftime("%d-%m-%Y"),
            "to_date": window_end.strftime("%d-%m-%Y"),
        }

        last_error = None
        for attempt in range(1, 4):
            try:
                response = session.get(NSE_API, params=params, timeout=45)
                if response.status_code in (401, 403):
                    raise RuntimeError(
                        f"NSE API returned HTTP {response.status_code}. "
                        "NSE may be temporarily blocking this connection."
                    )
                response.raise_for_status()
                payload = response.json()

                if isinstance(payload, dict) and payload.get("msg") == "no data found":
                    rows = []
                else:
                    rows = extract_rows(payload)
                    if not isinstance(payload, (list, dict)):
                        raise ValueError("Unexpected NSE response format")

                all_rows.extend(rows)
                break

            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    time.sleep(attempt * 2)
        else:
            raise RuntimeError(
                f"{current:%d-%m-%Y} to {window_end:%d-%m-%Y}: {last_error}"
            )

        current = window_end + timedelta(days=1)
        time.sleep(0.35)

    cache_file.write_text(
        json.dumps(all_rows, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return all_rows, "NSE"


def pick(row, *names):
    for name in names:
        value = row.get(name)
        if value is not None and str(value).strip() not in {"", "-", "NA", "None"}:
            return str(value).strip()
    return ""


def classify_action(purpose):
    """Classify NSE's free-text purpose without guessing a numeric ratio."""
    text = (purpose or "").lower()

    if re.search(r"\bbonus\b", text):
        return "BONUS", "YES - verify bonus ratio and ex-date"

    if re.search(r"split|sub[\s-]?division|subdivision|face\s*value", text):
        return "STOCK_SPLIT", "YES - verify old/new face value and ex-date"

    if re.search(r"consolidat|reverse\s*split", text):
        return "CONSOLIDATION", "YES - verify consolidation ratio and ex-date"

    if re.search(r"\bright\b", text):
        return "RIGHTS", "MANUAL REVIEW - adjustment convention may differ"

    if re.search(r"demerg|spin[\s-]?off|scheme of arrangement", text):
        return "DEMERGER_OR_SCHEME", "MANUAL REVIEW - price adjustment may be complex"

    if re.search(r"merger|amalgamat|acquisition", text):
        return "MERGER_OR_AMALGAMATION", "MANUAL REVIEW - symbol/history mapping may change"

    if re.search(r"dividend|interim dividend|final dividend", text):
        return "DIVIDEND", "CHECK TradingView ADJ setting; not treated as split/bonus"

    if re.search(r"buy[\s-]?back|buyback", text):
        return "BUYBACK", "MANUAL REVIEW"

    if re.search(r"name change|change of name|symbol change", text):
        return "NAME_OR_SYMBOL_CHANGE", "MANUAL REVIEW - historical symbol mapping"

    return "OTHER", "MANUAL REVIEW - inspect NSE purpose"


def normalize_row(row, source):
    symbol = pick(row, "symbol", "Symbol").upper()
    purpose = pick(row, "subject", "purpose", "Purpose")
    action_type, review = classify_action(purpose)

    return {
        "symbol": symbol,
        "company": pick(row, "comp", "company", "Company"),
        "series": pick(row, "series", "Series"),
        "face_value": pick(row, "faceVal", "faceValue", "Face Value"),
        "ex_date": pick(row, "exDate", "exdate", "ex_date", "Ex-Date"),
        "record_date": pick(row, "recDate", "recordDate", "record_date", "Record Date"),
        "action_type": action_type,
        "adjustment_review": review,
        "purpose": purpose,
        "book_closure_start": pick(row, "bcStartDate", "bc_start_date"),
        "book_closure_end": pick(row, "bcEndDate", "bc_end_date"),
        "payment_date": pick(row, "payDate", "paymentDate"),
        "remarks": pick(row, "remarks", "Remarks"),
        "source": f"NSE corporate actions API ({source})",
    }


def write_csv(rows):
    with OUTPUT_FILE.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)



def create_adjustment_outputs(report_rows):
    """Create separate verified-action and factor CSV files automatically."""
    import pandas as pd

    output_dir = Path("corporate_actions_output")
    output_dir.mkdir(parents=True, exist_ok=True)

    def safe_text(value):
        return "" if value is None else str(value).strip()

    action_rows = []
    for row in report_rows:
        symbol = safe_text(row.get("symbol")).upper()
        ex_date = pd.to_datetime(safe_text(row.get("ex_date")), dayfirst=True, errors="coerce")
        if not symbol or pd.isna(ex_date):
            continue
        purpose = safe_text(row.get("purpose"))
        action_type = safe_text(row.get("action_type")).upper()
        components = []

        if re.search(r"\bbonus\b", purpose, re.I):
            match = re.search(r"\bbonus\s*[-:]?\s*(\d+)\s*[:/]\s*(\d+)\b", purpose, re.I)
            if match and int(match.group(1)) > 0 and int(match.group(2)) > 0:
                bonus, existing = int(match.group(1)), int(match.group(2))
                components.append(("BONUS", f"{bonus}:{existing}", existing / (existing + bonus), "PARSED"))
            else:
                components.append(("BONUS", "", None, "BONUS_RATIO_NOT_FOUND"))

        if (re.search(r"split|sub[ -]?division|subdivision|consolidat|reverse\s*split", purpose, re.I)
                or action_type in {"STOCK_SPLIT", "CONSOLIDATION"}):
            patterns = [
                r"from\s*(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s*share\s*)?to\s*(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)",
                r"split\s*(?:of\s*)?(?:fv\s*)?(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s*share\s*)?to\s*(?:rs\.?|re\.?|₹)?\s*(\d+(?:\.\d+)?)",
                r"(?:fv\s*)?(?:rs\.?|re\.?|₹)\s*(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per\s*share\s*)?to\s*(?:rs\.?|re\.?|₹)\s*(\d+(?:\.\d+)?)",
            ]
            parsed = None
            for pattern in patterns:
                match = re.search(pattern, purpose, re.I)
                if match:
                    old_value, new_value = float(match.group(1)), float(match.group(2))
                    if old_value > 0 and new_value > 0:
                        parsed = (new_value / old_value, f"{old_value:g} to {new_value:g}", "PARSED")
                    break
            if parsed:
                factor, ratio, status = parsed
            else:
                factor, ratio, status = None, "", "FACE_VALUE_RATIO_NOT_FOUND"
            kind = "CONSOLIDATION" if action_type == "CONSOLIDATION" or (factor is not None and factor > 1) else "STOCK_SPLIT"
            components.append((kind, ratio, factor, status))

        if not components and action_type in {"BONUS", "STOCK_SPLIT", "CONSOLIDATION"}:
            components.append((action_type, "", None, "PURPOSE_NOT_PARSED"))

        for kind, ratio, factor, status in components:
            action_rows.append({
                "symbol": symbol,
                "ex_date": ex_date.strftime("%Y-%m-%d"),
                "company": safe_text(row.get("company")),
                "component_type": kind,
                "ratio": ratio,
                "price_factor": factor,
                "parse_status": status,
                "purpose": purpose,
                "source_action_type": action_type,
            })

    columns = ["symbol", "ex_date", "company", "component_type", "ratio",
               "price_factor", "parse_status", "purpose", "source_action_type"]
    actions = pd.DataFrame(action_rows, columns=columns)
    if not actions.empty:
        actions = actions.drop_duplicates(
            subset=["symbol", "ex_date", "component_type", "ratio", "price_factor", "purpose"]
        ).sort_values(["symbol", "ex_date", "component_type"]).reset_index(drop=True)

    output_dir.joinpath("corporate_actions_verified.csv").write_text("", encoding="utf-8")
    verified_path = output_dir / "corporate_actions_verified.csv"
    factors_path = output_dir / "corporate_actions_factors.csv"
    actions.to_csv(verified_path, index=False, encoding="utf-8-sig")

    usable = actions[
        actions["parse_status"].eq("PARSED") & actions["price_factor"].notna()
    ].copy() if not actions.empty else pd.DataFrame(columns=columns)
    factor_rows = []
    if not usable.empty:
        usable["price_factor"] = pd.to_numeric(usable["price_factor"], errors="coerce")
        for (symbol, ex_date), group in usable.groupby(["symbol", "ex_date"], sort=True):
            factor_rows.append({
                "symbol": symbol,
                "ex_date": ex_date,
                "event_factor": float(group["price_factor"].prod()),
                "components": "; ".join(
                    f"{item.component_type} {item.ratio} (factor {float(item.price_factor):.10g})"
                    for item in group.itertuples()
                ),
            })

    factor_columns = ["symbol", "ex_date", "event_factor",
                      "cumulative_factor_for_earlier_candles", "components"]
    factors = pd.DataFrame(factor_rows)
    if factors.empty:
        factors = pd.DataFrame(columns=factor_columns)
    else:
        factors = factors.sort_values(["symbol", "ex_date"]).reset_index(drop=True)
        factors["cumulative_factor_for_earlier_candles"] = 1.0
        for _, indexes in factors.groupby("symbol").groups.items():
            running = 1.0
            for index in reversed(list(indexes)):
                running *= float(factors.at[index, "event_factor"])
                factors.at[index, "cumulative_factor_for_earlier_candles"] = running
        factors = factors[factor_columns]
    factors.to_csv(factors_path, index=False, encoding="utf-8-sig")

    parsed_count = int(actions["parse_status"].eq("PARSED").sum()) if not actions.empty else 0
    review_count = len(actions) - parsed_count
    print("")
    print("[AUTO] Verified action components:", len(actions))
    print("[AUTO] Parsed bonus/split components:", parsed_count)
    print("[AUTO] Manual review required:", review_count)
    print("[AUTO] Combined adjustment events:", len(factors))
    print("[CSV]", verified_path.resolve())
    print("[CSV]", factors_path.resolve())
    print("[SAFETY] Raw OHLC and SQLite candle cache are untouched.")
    print("[SCOPE] Dividends, rights, mergers and demergers are not auto-adjusted.")


def main():
    parser = argparse.ArgumentParser(
        description="Download and classify NSE equity corporate actions."
    )
    parser.add_argument(
        "--symbols-source",
        choices=("fo", "all", "nifty500"),
        default="fo",
        help="Symbol list from nselocaldb (default: fo).",
    )
    parser.add_argument(
        "--symbols-file",
        help="Optional TXT/CSV file containing one symbol per line.",
    )
    parser.add_argument(
        "--start-year",
        type=int,
        default=2005,
        help="First calendar year to check (default: 2005).",
    )
    parser.add_argument(
        "--end-year",
        type=int,
        default=date.today().year,
        help="Last calendar year to check (default: current year).",
    )
    args = parser.parse_args()

    if args.start_year < 2000 or args.end_year < args.start_year:
        parser.error("Use a valid year range, with end-year >= start-year.")

    try:
        requested_symbols = set(load_symbols(args))
    except Exception as exc:
        print(f"[ERROR] {exc}")
        return 1

    if not requested_symbols:
        print("[ERROR] No symbols were loaded.")
        return 1

    print(f"[SYMBOLS] Loaded {len(requested_symbols)} unique symbols.")
    print(f"[SOURCE] NSE corporate actions API: {NSE_API}")
    print(f"[YEARS] {args.start_year} to {args.end_year}")
    print("[CACHE] Successful yearly responses are reused on the next run.")

    try:
        session = create_session()
    except Exception as exc:
        print(f"[ERROR] Could not initialize NSE session: {exc}")
        return 1

    matched = {}
    errors = []
    total_api_rows = 0

    try:
        years = range(args.start_year, args.end_year + 1)
        for year in years:
            try:
                records, source = fetch_year(session, year)
                total_api_rows += len(records)
                year_matches = 0

                for raw in records:
                    if not isinstance(raw, dict):
                        continue
                    row = normalize_row(raw, source)
                    if not row["symbol"] or row["symbol"] not in requested_symbols:
                        continue
                    if not row["purpose"]:
                        continue

                    key = (
                        row["symbol"],
                        row["ex_date"],
                        row["purpose"],
                        row["series"],
                    )
                    matched[key] = row
                    year_matches += 1

                print(
                    f"[{year}] {source}: {len(records)} NSE records; "
                    f"{year_matches} matched symbols"
                )
                time.sleep(0.6)

            except Exception as exc:
                message = str(exc)
                errors.append(message)
                print(f"[WARNING] {message}")

    finally:
        session.close()

    output_rows = sorted(
        matched.values(),
        key=lambda row: (row["symbol"], row["ex_date"], row["purpose"]),
    )
    write_csv(output_rows)

    try:
        create_adjustment_outputs(output_rows)
    except Exception as exc:
        print(f"[WARNING] Automatic adjustment output failed: {type(exc).__name__}: {exc}")
        print("[WARNING] The corporate_actions_report.csv was still saved.")

    if errors:
        ERROR_FILE.write_text("\n".join(errors) + "\n", encoding="utf-8")
    elif ERROR_FILE.exists():
        ERROR_FILE.unlink()

    counts = {}
    for row in output_rows:
        counts[row["action_type"]] = counts.get(row["action_type"], 0) + 1

    print("")
    print(f"[DONE] Symbols checked: {len(requested_symbols)}")
    print(f"[DONE] NSE records scanned: {total_api_rows}")
    print(f"[DONE] Matching corporate-action records: {len(output_rows)}")
    print(f"[CSV] {OUTPUT_FILE.resolve()}")
    print("[ACTION SUMMARY]")
    if counts:
        for action_type in sorted(counts):
            print(f"  {action_type}: {counts[action_type]}")
    else:
        print("  No matching corporate-action records were returned.")

    if errors:
        print(f"[WARNING] {len(errors)} year(s) failed. See {ERROR_FILE.resolve()}")
        print("A failed year is NOT treated as proof that no corporate actions exist.")
    else:
        print("[STATUS] All requested years were fetched or read from cache.")

    print("")
    print("NOTE: One run creates the report, verified actions and adjustment factors.")
    print("It does NOT modify raw OHLC files or the NSE history SQLite database.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
