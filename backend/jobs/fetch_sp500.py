"""Fetch the current S&P 500 constituent list and save it.

The CSV is written next to this script. Firestore is updated in the same run,
using the 10-digit CIK as the document id in the `sp500_companies` collection.

Render deletes the cron machine when this process exits, so the CSV does not
survive there. Firestore is the copy that remains.

Credentials (same as the other Kurio jobs):
  FIREBASE_SERVICE_ACCOUNT_JSON = file path, raw JSON, or base64 JSON

Run:
  python backend/jobs/fetch_sp500.py
  python backend/jobs/fetch_sp500.py --skip-upload
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
from pathlib import Path

import pandas as pd
import requests

WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "sp500_companies.csv"
DEFAULT_COLLECTION = "sp500_companies"
MIN_COMPANIES = 450
BATCH_SIZE = 400
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    )
}

# Wikipedia column -> field name on the Firestore document.
# `symbol` and `security` are lowercase because that is how the collection was created.
SHARED_FIELDS = {
    "Date added": "Date added",
    "Founded": "Founded",
    "GICS Sub-Industry": "GICS Sub-Industry",
    "GICS Sector": "GICS Sector",
    "Headquarters Location": "Headquarters Location",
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


def _cell(value: object) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def _join_unique(existing: str, addition: str) -> str:
    parts = [part for part in existing.split(", ") if part]
    if addition and addition not in parts:
        parts.append(addition)
    return ", ".join(parts)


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


def build_documents(df: pd.DataFrame) -> dict[str, dict[str, str]]:
    """One Firestore document per CIK. Dual-class tickers share that document."""
    required = ["CIK", "Symbol", "Security", *SHARED_FIELDS]
    missing = [column for column in required if column not in df.columns]
    if missing:
        raise ValueError(f"Wikipedia table is missing columns: {', '.join(missing)}")

    documents: dict[str, dict[str, str]] = {}
    for _, row in df.iterrows():
        cik = _format_cik(row["CIK"])
        symbol = _cell(row["Symbol"])
        if not cik:
            raise ValueError(f"Missing CIK for symbol {symbol or '(blank)'}")

        incoming = {field: _cell(row[column]) for column, field in SHARED_FIELDS.items()}
        incoming["security"] = _cell(row["Security"])
        incoming["symbol"] = symbol

        current = documents.get(cik)
        if current is None:
            documents[cik] = incoming
            continue

        current["symbol"] = ", ".join(sorted(_join_unique(current["symbol"], symbol).split(", ")))
        current["security"] = _join_unique(current["security"], incoming["security"])
        for field, value in incoming.items():
            if field in ("symbol", "security"):
                continue
            current[field] = _join_unique(current[field], value)

    return documents


def _load_service_account_info(raw_value: str) -> dict:
    trimmed = raw_value.strip()
    if not trimmed:
        raise ValueError("FIREBASE_SERVICE_ACCOUNT_JSON is empty")

    path = Path(trimmed)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))

    if trimmed.startswith("{"):
        return json.loads(trimmed)

    decoded = base64.b64decode(trimmed).decode("utf-8")
    return json.loads(decoded)


def _firestore_client():
    from google.cloud import firestore
    from google.oauth2 import service_account

    raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON") or os.getenv("FIREBASE_SERVICE_ACCOUNT")
    if not raw:
        raise RuntimeError(
            "Set FIREBASE_SERVICE_ACCOUNT_JSON to a JSON file path, raw JSON, or base64 JSON."
        )

    info = _load_service_account_info(raw)
    credentials = service_account.Credentials.from_service_account_info(info)
    project = os.getenv("GCP_PROJECT_ID") or info.get("project_id")
    return firestore.Client(project=project, credentials=credentials)


def _commit_batches(db, operations: list[tuple[str, object, dict | None]]) -> None:
    for start in range(0, len(operations), BATCH_SIZE):
        batch = db.batch()
        for action, ref, payload in operations[start : start + BATCH_SIZE]:
            if action == "set":
                batch.set(ref, payload)
            else:
                batch.delete(ref)
        batch.commit()


def upload_documents(documents: dict[str, dict[str, str]], collection_name: str) -> tuple[int, int]:
    """Upsert current constituents and delete CIKs that left the index."""
    if len(documents) < MIN_COMPANIES:
        raise RuntimeError(
            f"Refusing to update Firestore: only {len(documents)} companies were parsed."
        )

    db = _firestore_client()
    collection = db.collection(collection_name)
    current_ids = set(documents)

    operations: list[tuple[str, object, dict | None]] = [
        ("set", collection.document(cik), payload)
        for cik, payload in sorted(documents.items())
    ]
    removed = [
        doc_ref
        for doc_ref in collection.list_documents()
        if doc_ref.id not in current_ids
    ]
    operations.extend(("delete", doc_ref, None) for doc_ref in removed)
    _commit_batches(db, operations)
    return len(documents), len(removed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch the S&P 500 constituent list and store it in Firestore."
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
    parser.add_argument(
        "--collection",
        default=os.getenv("SP500_COMPANIES", DEFAULT_COLLECTION),
        help=f"Firestore collection (default: {DEFAULT_COLLECTION})",
    )
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Write the CSV only. Use this for a local check without Firebase credentials.",
    )
    args = parser.parse_args(argv)

    try:
        df = fetch_sp500_companies()
        documents = build_documents(df)
    except (requests.RequestException, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1

    if "Symbol" not in df.columns or df.empty:
        print("Wikipedia table did not contain an S&P 500 constituent list.", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.output, index=False)
    print(f"Wrote {len(df)} rows ({len(documents)} companies) to {args.output}")
    if args.preview > 0:
        print(df.head(args.preview).to_string(index=False))

    combined = [
        f"{cik} ({payload['symbol']})"
        for cik, payload in sorted(documents.items())
        if ", " in payload["symbol"]
    ]
    if combined:
        print("Share classes stored on one CIK: " + "; ".join(combined))

    if args.skip_upload:
        print("Skipped Firestore upload.")
        return 0

    try:
        written, removed = upload_documents(documents, args.collection)
    except Exception as error:
        print(f"Firestore upload failed: {error}", file=sys.stderr)
        return 1

    print(
        f"Upserted {written} companies in Firestore collection {args.collection}. "
        f"Removed {removed} former constituents."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
