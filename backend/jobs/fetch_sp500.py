"""Fetch the current S&P 500 constituent list from Wikipedia and save it as CSV.

Run from the repo (with the backend/jobs requirements installed):

    python backend/jobs/fetch_sp500.py
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

import pandas as pd
import requests

WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "sp500_companies.csv"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    )
}


def _format_cik(value: object) -> str:
    """Return a 10-digit CIK. Pandas often reads the Wikipedia column as a float."""
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    digits = "".join(character for character in text if character.isdigit())
    if not digits:
        return ""
    return digits.zfill(10)


def fetch_sp500_companies() -> pd.DataFrame:
    response = requests.get(WIKI_URL, headers=HEADERS, timeout=30)
    response.raise_for_status()

    # Wrap the HTML string so pandas does not warn about passing a literal.
    tables = pd.read_html(io.StringIO(response.text))
    df_cleaned = tables[0].copy()

    if "CIK" in df_cleaned.columns:
        df_cleaned["CIK"] = df_cleaned["CIK"].map(_format_cik)

    for column in df_cleaned.columns:
        if pd.api.types.is_datetime64_any_dtype(df_cleaned[column]):
            df_cleaned[column] = df_cleaned[column].dt.strftime("%Y-%m-%d")

    return df_cleaned


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch the S&P 500 constituent list from Wikipedia."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"CSV path to write (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--preview",
        type=int,
        default=10,
        help="Rows to print after saving. Use 0 to skip the preview.",
    )
    args = parser.parse_args(argv)

    df = fetch_sp500_companies()
    if "Symbol" not in df.columns or df.empty:
        print("Wikipedia table did not contain an S&P 500 constituent list.", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.output, index=False)
    print(f"Wrote {len(df)} companies to {args.output}")
    if args.preview > 0:
        print(df.head(args.preview).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
