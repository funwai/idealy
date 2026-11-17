"""
Run sankey_batch for every ticker and year on the Kurio data-availability page.

That page loads successful 10-K ingestions from the RAG API:

    https://one0k-rag-query.onrender.com/api/ingestion/files?status=success&limit=500

Each returned filing is one ticker and one year. This script keeps those pairs
(whitespace in a ticker is removed, so the stray "ED " row is the same filing
as ED 2025) and generates a diagram for each pair.

    python sankey_available.py --list-only
    python sankey_available.py
    python sankey_available.py --to-firebase
    python sankey_available.py --limit 5

Statements are read from Firestore, the same way as:

    python sankey_batch.py --from-firestore --tickers AAPL --years 2025
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from sankey_batch import (
    DEFAULT_BUCKET,
    DEFAULT_OUTPUT,
    DEFAULT_TICKERS,
    fetch_firestore_job,
    generate_job,
    load_ticker_table,
    open_clients,
    upload_diagram,
)

API_BASE = "https://one0k-rag-query.onrender.com"
SITE_LIMIT = 500
ATTEMPTS = 3
TIMEOUT_SECONDS = 90


def availability_url(api_base: str) -> str:
    return f"{api_base.rstrip('/')}/api/ingestion/files?status=success&limit={SITE_LIMIT}"


def fetch_available_filings(api_base: str) -> list[dict]:
    """Load the same successful filings the data-availability page shows."""
    url = availability_url(api_base)
    last_error: Exception | None = None
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                payload = json.load(response)
            items = payload.get("items") or []
            if not isinstance(items, list):
                raise RuntimeError("Availability response did not contain a list of filings.")
            if len(items) >= SITE_LIMIT:
                print(
                    f"The availability API returned {len(items)} filings, which is its maximum of {SITE_LIMIT}. "
                    "The site list may be shorter than every successful filing."
                )
            return items
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, RuntimeError) as exc:
            last_error = exc
            if attempt + 1 < ATTEMPTS:
                time.sleep(2 * (attempt + 1))
                continue
    raise RuntimeError(f"Could not load data availability from {url}: {last_error}") from last_error


def filing_pairs(items: list[dict]) -> list[tuple[str, int]]:
    """Return the unique ticker-year pairs, with surrounding spaces removed."""
    pairs = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        raw = item.get("ticker") or str(item.get("id") or "").split("_")[0]
        ticker = str(raw).strip().upper()
        year = item.get("year")
        if not ticker or year is None:
            continue
        try:
            year = int(year)
        except (TypeError, ValueError):
            continue
        pairs.add((ticker, year))
    return sorted(pairs)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Sankey diagrams for the tickers and years on the Kurio data-availability page."
    )
    parser.add_argument("--api-base", default=API_BASE, help="RAG API origin. Defaults to the live Kurio API.")
    parser.add_argument("--list-only", action="store_true", help="Print the ticker-year pairs and do not generate diagrams.")
    parser.add_argument("--limit", type=int, default=0, help="Stop after this many filings. 0 means every available filing.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--tickers-file", type=Path, default=DEFAULT_TICKERS, help="CSV used for company names on the diagrams.")
    parser.add_argument("--tolerance", type=float, default=1.0, help="Dollar tolerance used by the validator.")
    parser.add_argument("--service-account", help="Firebase service account file, raw JSON, or base64 JSON.")
    parser.add_argument("--to-firebase", action="store_true", help="Upload each diagram to Firebase Storage and record it on the filing.")
    parser.add_argument("--bucket", help="Firebase Storage bucket. Defaults to GCP_STORAGE_BUCKET or the project bucket.")
    parser.add_argument("--json-only", action="store_true", help="Write sankey.json and validation.json without HTML.")
    parser.add_argument("--embed-plotly", action="store_true", help="Embed Plotly in each HTML file instead of loading it from a CDN.")
    args = parser.parse_args()

    try:
        items = fetch_available_filings(args.api_base)
    except RuntimeError as exc:
        print(exc)
        raise SystemExit(2)

    pairs = filing_pairs(items)
    if args.limit and args.limit > 0:
        pairs = pairs[: args.limit]
    companies = len({ticker for ticker, _year in pairs})
    print(f"Loaded {len(items)} successful filings from {availability_url(args.api_base)}.")
    print(f"{companies} companies, {len(pairs)} ticker-year diagrams.")
    if not pairs:
        print("No ticker-year filings were available.")
        raise SystemExit(2)

    if args.list_only:
        current = None
        years: list[int] = []
        for ticker, year in pairs:
            if ticker != current:
                if current is not None:
                    print(f"{current} {', '.join(str(value) for value in years)}")
                current = ticker
                years = [year]
            else:
                years.append(year)
        if current is not None:
            print(f"{current} {', '.join(str(value) for value in years)}")
        return

    names = {}
    if args.tickers_file.exists():
        _symbols, names = load_ticker_table(args.tickers_file)

    try:
        db, storage_client = open_clients(args.service_account)
    except RuntimeError as exc:
        print(exc)
        raise SystemExit(2)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    html_error = None
    for ticker, year in pairs:
        try:
            job = fetch_firestore_job(db, storage_client, ticker, year)
        except Exception as exc:
            print(f"{ticker} {year} error: {exc}")
            results.append({"ticker": ticker, "year": year, "status": "error", "ok": False, "failures": [str(exc)]})
            continue
        try:
            results.append(
                generate_job(job, args.output_dir, names, args.tolerance, args.embed_plotly, args.json_only)
            )
        except ModuleNotFoundError as exc:
            if exc.name == "plotly":
                html_error = "Plotly is not installed, so HTML diagrams were not written. pip install -r requirements.txt"
                print(html_error)
                results.append(
                    generate_job(job, args.output_dir, names, args.tolerance, args.embed_plotly, json_only=True)
                )
                args.json_only = True
            else:
                print(f"{ticker} {year} error: {exc}")
                results.append({"ticker": ticker, "year": year, "status": "error", "ok": False, "failures": [str(exc)]})
        except Exception as exc:
            print(f"{ticker} {year} error: {exc}")
            results.append({"ticker": ticker, "year": year, "status": "error", "ok": False, "failures": [str(exc)]})

    counts = {"ok": 0, "failed": 0, "missing": 0, "error": 0}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": availability_url(args.api_base),
        "filings_returned": len(items),
        "output_dir": str(args.output_dir),
        "counts": counts,
        "diagrams": results,
    }
    report_path = args.output_dir / "available_batch_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    firebase_report = None
    if args.to_firebase:
        try:
            bucket_name = args.bucket or os.getenv("GCP_STORAGE_BUCKET") or DEFAULT_BUCKET
            bucket = storage_client.bucket(bucket_name)
            for result in results:
                try:
                    stored = upload_diagram(bucket, db, result)
                except Exception as exc:
                    print(f"{result.get('ticker')} {result.get('year')} upload failed: {exc}")
                    result["upload_error"] = str(exc)
                    continue
                if stored:
                    result["firebase"] = stored
                    print(f"Uploaded {stored}")
            report_object = "sankey/available_batch_report.json"
            firebase_report = f"gs://{bucket.name}/{report_object}"
            report["firebase_report"] = firebase_report
            report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            bucket.blob(report_object).upload_from_filename(
                str(report_path),
                content_type="application/json; charset=utf-8",
            )
        except RuntimeError as exc:
            print(exc)
            raise SystemExit(2)

    print(
        f"Generated {counts['ok'] + counts['failed']} diagrams "
        f"({counts['ok']} passed, {counts['failed']} failed, {counts['missing']} missing, {counts['error']} errors). "
        f"Report: {report_path}"
    )
    if firebase_report:
        print(f"Firebase report: {firebase_report}")
    upload_failures = sum(1 for result in results if result.get("upload_error"))
    if html_error or counts["failed"] or counts["error"] or upload_failures or counts["ok"] + counts["failed"] == 0:
        raise SystemExit(1 if counts["failed"] or counts["error"] or upload_failures else 2)


if __name__ == "__main__":
    main()
