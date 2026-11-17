"""
Upload the income-statement Sankey diagram for a filing.

The diagram is the income-statement flow only. It is stored on that filing:

    gs://<bucket>/filings/{ticker}/{year}/incomeStatementSankey.html
    gs://<bucket>/filings/{ticker}/{year}/incomeStatementSankey.json

Firestore stores those paths on
    companies/{ticker}/filings/{year}_10K/statements/incomeStatementSankey

The graph can come from a diagram sankey_batch.py already wrote, or this
script can build it from the income statement.

    python sankey_upload.py
    python sankey_upload.py --from-firestore --tickers AAPL --years 2024
    python sankey_upload.py --input-dir input --tickers AAPL --years 2024

Credentials match the other backend jobs:
    FIREBASE_SERVICE_ACCOUNT_JSON = file path, raw JSON, or base64 JSON
    GCP_PROJECT_ID = funwai-resume   (optional)
    GCP_STORAGE_BUCKET = funwai-resume.firebasestorage.app   (optional)
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from sankey_batch import (
    DEFAULT_BUCKET,
    DEFAULT_OUTPUT,
    DEFAULT_TICKERS,
    discover_firestore,
    discover_local,
    figure_for,
    load_ticker_table,
    open_clients,
    parse_symbol_list,
    parse_year_list,
)
from sankey_generator import statements_to_sankey
from sankey_validator import validate_sankey

INCOME = "income"
HTML_NAME = "incomeStatementSankey.html"
JSON_NAME = "incomeStatementSankey.json"
STATEMENT_DOC = "incomeStatementSankey"
CASH_INFERRED = {"operating", "investing", "financing", "change", "begin", "end"}


def filing_object(ticker: str, year: int, filename: str) -> str:
    """Object path under /filings/<ticker>/<year>."""
    return f"filings/{ticker}/{int(year)}/{filename}"


def income_diagram(graph: dict) -> dict:
    """Keep the income-statement nodes and links from a generated diagram."""
    links = [link for link in graph.get("links") or [] if link.get("statement") == INCOME]
    used = {link["source"] for link in links} | {link["target"] for link in links}
    nodes = [node for node in graph.get("nodes") or [] if node.get("id") in used]
    reported = graph.get("reported") if isinstance(graph.get("reported"), dict) else {}
    income = reported.get("income") if isinstance(reported.get("income"), dict) else {}
    inferred = graph.get("inferred") if isinstance(graph.get("inferred"), dict) else {}
    notes = [note for note in graph.get("notes") or [] if "cash" not in note.lower()]
    plugs = [plug for plug in graph.get("plugs") or [] if plug.get("statement") == INCOME]
    return {
        "ticker": graph.get("ticker"),
        "year": graph.get("year"),
        "statement": INCOME,
        "nodes": nodes,
        "links": links,
        "notes": notes,
        "reported": {"income": income, "cash_flow": {}},
        "inferred": {key: value for key, value in inferred.items() if key not in CASH_INFERRED},
        "plugs": plugs,
    }


def build_income_diagram(income_statement: dict, ticker: str, year: int) -> dict:
    """Build an income-statement diagram from the stored statement."""
    graph = statements_to_sankey(income_statement, None, ticker=ticker, year=year)
    return income_diagram(graph)


def render_income_html(title: str, graph: dict, validation: dict, embed_plotly: bool) -> str:
    """Return a single-page income-statement Sankey."""
    figure = figure_for(graph, INCOME, f"{title} — Income statement")
    if figure is None:
        chart = "<p>No income-statement flow was drawn.</p>"
    else:
        chart = figure.to_html(
            full_html=False,
            include_plotlyjs="inline" if embed_plotly else "cdn",
        )

    failures = [check for check in validation["checks"] if check["status"] == "fail"]
    warnings = [check for check in validation["checks"] if check["status"] == "warning"]
    notes = graph.get("notes") or []
    status = "Passed" if validation["ok"] and not warnings else ("Needs review" if validation["ok"] else "Failed")
    status_class = "ok" if validation["ok"] and not warnings else ("warn" if validation["ok"] else "bad")
    items = [f"<li class='{escape(check['status'])}'>{escape(check['message'])}</li>" for check in failures + warnings]
    items.extend(f"<li>{escape(note)}</li>" for note in notes)
    summary = validation["summary"]
    detail = "".join(items) or "<li>No notes.</li>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{escape(title)} — Income statement</title>
  <style>
    body {{ margin: 0; font-family: Georgia, "Times New Roman", serif; background: #FCFFFF; color: #0E2B4D; }}
    main {{ max-width: 1200px; margin: 0 auto; padding: 28px 20px 48px; }}
    h1 {{ font-size: 1.8rem; margin-bottom: 0.2rem; }}
    .status {{ display: inline-block; padding: 0.2rem 0.6rem; border-radius: 999px; font-family: Arial, sans-serif; font-size: 0.85rem; }}
    .ok {{ background: #E5F4EA; color: #1E6B3A; }}
    .warn {{ background: #FFF4DE; color: #8A5A00; }}
    .bad {{ background: #FDE8E4; color: #8E2F23; }}
    section {{ margin-top: 1.5rem; }}
    ul {{ line-height: 1.45; }}
  </style>
</head>
<body>
  <main>
    <h1>{escape(title)}</h1>
    <p>Income statement</p>
    <p><span class="status {status_class}">{status}</span>
       {summary["pass"]} passed, {summary["fail"]} failed, {summary["warning"]} warnings.</p>
    <section>
      <h2>Income statement</h2>
      {chart}
    </section>
    <section>
      <h2>Reconciliation</h2>
      <ul>{detail}</ul>
    </section>
  </main>
</body>
</html>
"""


def write_income_files(
    graph: dict,
    validation: dict,
    output_dir: Path,
    company_names: dict[str, str],
    embed_plotly: bool,
) -> dict:
    """Write the income-statement HTML and JSON for one ticker and year."""
    ticker = str(graph.get("ticker") or "").strip().upper()
    year = graph.get("year")
    folder = output_dir / ticker / str(year)
    folder.mkdir(parents=True, exist_ok=True)
    json_path = folder / JSON_NAME
    html_path = folder / HTML_NAME
    json_path.write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    company = company_names.get(ticker, ticker)
    title = f"{company} ({ticker}) {year}"
    html_path.write_text(render_income_html(title, graph, validation, embed_plotly), encoding="utf-8")
    return {"json": json_path, "html": html_path}


def upload_income_diagram(bucket, db, ticker: str, year: int, html_path: Path, json_path: Path, ok: bool) -> str:
    """Upload the income-statement diagram and point the filing at it."""
    from google.cloud import firestore

    html_object = filing_object(ticker, year, HTML_NAME)
    json_object = filing_object(ticker, year, JSON_NAME)
    bucket.blob(html_object).upload_from_filename(str(html_path), content_type="text/html; charset=utf-8")
    bucket.blob(json_object).upload_from_filename(str(json_path), content_type="application/json; charset=utf-8")
    html_gs = f"gs://{bucket.name}/{html_object}"
    json_gs = f"gs://{bucket.name}/{json_object}"

    filing_ref = db.collection("companies").document(ticker).collection("filings").document(f"{int(year)}_10K")
    filing_ref.set(
        {
            "ticker": ticker,
            "year": int(year),
            "type": "10-K",
            "updatedAt": firestore.SERVER_TIMESTAMP,
        },
        merge=True,
    )
    filing_ref.collection("statements").document(STATEMENT_DOC).set(
        {
            "statementType": STATEMENT_DOC,
            "storageGsPath": html_gs,
            "storageObject": html_object,
            "htmlGsPath": html_gs,
            "jsonGsPath": json_gs,
            "jsonObject": json_object,
            "ok": ok,
            "updatedAt": firestore.SERVER_TIMESTAMP,
        },
        merge=True,
    )
    return html_gs


def discover_generated(output_dir: Path, tickers: set[str] | None, years: set[int] | None) -> list[dict]:
    """Read diagrams sankey_batch.py already wrote and keep the income statement."""
    jobs = []
    if not output_dir.exists():
        return jobs
    for path in sorted(output_dir.glob("*/*/sankey.json")):
        ticker = path.parent.parent.name.strip().upper()
        if not path.parent.name.isdigit():
            continue
        year = int(path.parent.name)
        if tickers and ticker not in tickers:
            continue
        if years and year not in years:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            print(f"Skipping unreadable JSON: {path}")
            continue
        if not isinstance(payload, dict) or "links" not in payload:
            print(f"Skipping a file that is not a Sankey graph: {path}")
            continue
        payload["ticker"] = ticker
        payload["year"] = year
        jobs.append(
            {
                "ticker": ticker,
                "year": year,
                "graph": income_diagram(payload),
                "source": str(path),
            }
        )
    return jobs


def prepare_job(job: dict, output_dir: Path, company_names: dict[str, str], tolerance: float, embed_plotly: bool) -> dict:
    """Turn one ticker-year into local income-statement diagram files."""
    ticker = job.get("ticker")
    year = job.get("year")
    label = f"{ticker} {year}" if year is not None else str(ticker)
    if not ticker or year is None:
        print(f"{label} missing income statement")
        return {"ticker": ticker, "year": year, "status": "missing", "source": job.get("source")}
    graph = job.get("graph")
    if graph is None and job.get("income_statement"):
        graph = build_income_diagram(job["income_statement"], ticker, year)
    if not graph or not graph.get("links"):
        print(f"{label} missing income statement")
        return {"ticker": ticker, "year": year, "status": "missing", "source": job.get("source")}

    validation = validate_sankey(
        graph,
        job.get("income_statement"),
        None,
        tolerance=tolerance,
    )
    paths = write_income_files(graph, validation, output_dir, company_names, embed_plotly)
    status = "ok" if validation["ok"] else "failed"
    print(f"{label} {status}")
    return {
        "ticker": ticker,
        "year": year,
        "status": status,
        "ok": validation["ok"],
        "source": job.get("source"),
        "html": str(paths["html"]),
        "json": str(paths["json"]),
        "object": filing_object(ticker, year, HTML_NAME),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload an income-statement Sankey diagram to /filings/<ticker>/<year>.")
    parser.add_argument("--input-dir", type=Path, help="Folder of local statement JSON files.")
    parser.add_argument("--from-firestore", action="store_true", help="Read income statements from Firestore and Firebase Storage.")
    parser.add_argument("--tickers", help="Comma-separated tickers. Firestore defaults to all_SP500_companies.csv.")
    parser.add_argument("--years", help="Comma-separated filing years.")
    parser.add_argument("--tickers-file", type=Path, default=DEFAULT_TICKERS, help="CSV or text file of tickers.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT, help="Local diagrams. Defaults to the batch output folder.")
    parser.add_argument("--limit", type=int, default=0, help="Stop after this many ticker-year pairs. 0 means no limit.")
    parser.add_argument("--tolerance", type=float, default=1.0, help="Dollar tolerance used by the validator.")
    parser.add_argument("--service-account", help="Firebase service account file, raw JSON, or base64 JSON.")
    parser.add_argument("--bucket", help="Firebase Storage bucket. Defaults to GCP_STORAGE_BUCKET or the project bucket.")
    parser.add_argument("--embed-plotly", action="store_true", help="Embed Plotly in each HTML file instead of loading it from a CDN.")
    parser.add_argument("--local-only", action="store_true", help="Write the diagram locally and skip the Firebase upload.")
    args = parser.parse_args()

    if args.from_firestore and args.input_dir:
        parser.error("Use either --input-dir or --from-firestore.")

    tickers = parse_symbol_list(args.tickers)
    years = parse_year_list(args.years)
    names = {}
    file_tickers = []
    if args.tickers_file.exists():
        file_tickers, names = load_ticker_table(args.tickers_file)

    if args.from_firestore:
        chosen = sorted(tickers) if tickers else file_tickers
        if not chosen:
            parser.error("No tickers to read. Pass --tickers or a tickers file.")
        try:
            jobs = discover_firestore(chosen, years, args.service_account)
        except RuntimeError as exc:
            print(exc)
            raise SystemExit(2)
    elif args.input_dir:
        if not args.input_dir.exists():
            parser.error(f"Input folder does not exist: {args.input_dir}")
        jobs = discover_local(args.input_dir, tickers, years)
    else:
        jobs = discover_generated(args.output_dir, tickers, years)

    if args.limit and args.limit > 0:
        jobs = jobs[: args.limit]
    if not jobs:
        print(
            "No income-statement diagrams matched. "
            "Pass --from-firestore or --input-dir, or generate sankey.json with sankey_batch.py first."
        )
        raise SystemExit(2)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for job in jobs:
        try:
            results.append(prepare_job(job, args.output_dir, names, args.tolerance, args.embed_plotly))
        except ModuleNotFoundError as exc:
            if exc.name == "plotly":
                print("Plotly is not installed, so the income-statement diagram was not written. pip install -r requirements.txt")
                raise SystemExit(2)
            print(f"{job.get('ticker')} {job.get('year')} error: {exc}")
            results.append({"ticker": job.get("ticker"), "year": job.get("year"), "status": "error", "ok": False})
        except Exception as exc:
            print(f"{job.get('ticker')} {job.get('year')} error: {exc}")
            results.append({"ticker": job.get("ticker"), "year": job.get("year"), "status": "error", "ok": False, "error": str(exc)})

    if not args.local_only:
        try:
            db, storage_client = open_clients(args.service_account)
            bucket_name = args.bucket or os.getenv("GCP_STORAGE_BUCKET") or DEFAULT_BUCKET
            bucket = storage_client.bucket(bucket_name)
        except RuntimeError as exc:
            print(exc)
            raise SystemExit(2)
        for result in results:
            if result.get("status") in {"missing", "error"} or not result.get("html"):
                continue
            try:
                stored = upload_income_diagram(
                    bucket,
                    db,
                    result["ticker"],
                    result["year"],
                    Path(result["html"]),
                    Path(result["json"]),
                    bool(result.get("ok")),
                )
            except Exception as exc:
                print(f"{result.get('ticker')} {result.get('year')} upload failed: {exc}")
                result["upload_error"] = str(exc)
                continue
            result["firebase"] = stored
            print(f"Uploaded {stored}")

    counts = {"ok": 0, "failed": 0, "missing": 0, "error": 0}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "statement": INCOME,
        "output_dir": str(args.output_dir),
        "counts": counts,
        "diagrams": results,
    }
    report_path = args.output_dir / "income_statement_upload_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    uploaded = sum(1 for result in results if result.get("firebase"))
    upload_failures = sum(1 for result in results if result.get("upload_error"))
    print(
        f"Prepared {counts['ok'] + counts['failed']} income-statement diagrams "
        f"({counts['ok']} passed, {counts['failed']} failed, {counts['missing']} missing, {counts['error']} errors). "
        f"Uploaded {uploaded}. Report: {report_path}"
    )
    if counts["failed"] or counts["error"] or upload_failures or uploaded + counts["ok"] + counts["failed"] == 0:
        raise SystemExit(1 if counts["failed"] or counts["error"] or upload_failures else 2)


if __name__ == "__main__":
    main()
