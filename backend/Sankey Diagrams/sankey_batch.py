"""
Generate a Sankey diagram for every ticker and filing year.

Each diagram has two flows when the statements exist: the income statement,
and the cash flow. A validator report is written beside every diagram.

Local statements (either layout works):

    input/AAPL/2024/incomeStatement.json
    input/AAPL/2024/cashFlow.json

    input/AAPL_2024.json
        {"ticker": "AAPL", "year": 2024, "income_statement": {...}, "cash_flow": {...}}

Firestore uses the same layout as the financial API:
companies/{ticker}/filings/{year}_10K/statements/{incomeStatement|cashFlow}

    python sankey_batch.py --input-dir input
    python sankey_batch.py --from-firestore --tickers AAPL,MSFT --years 2023,2024
    python sankey_batch.py --from-firestore --to-firebase --tickers AAPL --years 2024

--to-firebase uploads each diagram next to that filing's statements:
    gs://<bucket>/filings/{ticker}/{year}/sankey/sankey.html
    gs://<bucket>/filings/{ticker}/{year}/sankey/sankey.json
    gs://<bucket>/filings/{ticker}/{year}/sankey/validation.json
and stores the paths on
    companies/{ticker}/filings/{year}_10K/statements/sankey

Credentials for Firestore, matching the other backend jobs:
    FIREBASE_SERVICE_ACCOUNT_JSON = file path, raw JSON, or base64 JSON
    GCP_PROJECT_ID = funwai-resume   (optional)
    GCP_STORAGE_BUCKET = funwai-resume.firebasestorage.app   (optional)
"""

from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from sankey_generator import statements_to_sankey
from sankey_validator import validate_sankey

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
DEFAULT_OUTPUT = SCRIPT_DIR / "output"
DEFAULT_TICKERS = BACKEND_DIR / "all_SP500_companies.csv"
DEFAULT_BUCKET = "funwai-resume.firebasestorage.app"
FILING_ID = re.compile(r"^(\d{4})_10K$", re.IGNORECASE)
FILE_STUB = re.compile(r"^([A-Za-z][A-Za-z0-9.\-]*)[_-](\d{4})$")
INCOME_FILES = {"incomestatement.json", "income_statement.json"}
CASH_FILES = {"cashflow.json", "cash_flow.json"}

NODE_COLORS = {
    "revenue": "#1B6CA8",
    "profit": "#2E7D4F",
    "expense": "#C44536",
    "loss": "#8C3A4B",
    "cash": "#3D5A80",
    "reconciling": "#C48A1A",
    "other": "#6C757D",
}
GROUP_ORDER = {"profit": 0, "revenue": 1, "cash": 2, "loss": 3, "expense": 4, "reconciling": 5, "other": 6}
SHORT_LABELS = {
    "Cash from day-to-day business (Operating Cashflow)": "Operating cash flow",
    "Cash from investments (Buying/Selling assets)": "Investing cash flow",
    "Cash from investors and loans (Financing activities)": "Financing cash flow",
    "Buying equipment/buildings (Capital Expenditure)": "Capital expenditure",
    "Cash at the beginning of the period": "Opening cash",
    "Cash remaining at the end of the period": "Ending cash",
    "Depreciation (wear & tear on assets)": "Depreciation",
    "Net profit (or loss if negative)": "Net income",
    "Money raised from issuing new shares": "Share issuance",
    "Money spent buying back shares of company": "Share buybacks",
    "Borrowed money (New loans or bonds)": "New borrowing",
    "Dividends paid to shareholders": "Dividends",
    "Balancing outflow (operating income)": "Other non-operating",
    "Balancing inflow (operating income)": "Other non-operating",
    "Balancing outflow (pretax income)": "Tax reconciliation",
    "Balancing inflow (pretax income)": "Tax reconciliation",
    "Balancing outflow (revenue)": "Revenue reconciliation",
    "Balancing inflow (revenue)": "Revenue reconciliation",
    "Balancing outflow (gross profit)": "Operating reconciliation",
    "Balancing inflow (gross profit)": "Operating reconciliation",
}


def money(value: float) -> str:
    sign = "-" if value < 0 else ""
    amount = abs(value)
    if amount >= 1_000_000_000_000:
        text = f"{amount / 1_000_000_000_000:.1f}T"
    elif amount >= 1_000_000_000:
        text = f"{amount / 1_000_000_000:.1f}B"
    elif amount >= 1_000_000:
        text = f"{amount / 1_000_000:.1f}M"
    elif amount >= 1_000:
        text = f"{amount / 1_000:.1f}K"
    else:
        text = f"{amount:.0f}"
    return f"{sign}${text}"


def hex_rgba(color: str, alpha: float) -> str:
    h = color.lstrip("#")
    red, green, blue = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({red},{green},{blue},{alpha})"


def load_ticker_table(path: Path) -> tuple[list[str], dict[str, str]]:
    """Return ticker symbols and display names from the S&P file or a plain list."""
    text = path.read_text(encoding="utf-8-sig")
    names = {}
    if path.suffix.lower() == ".csv" or text.lower().startswith("symbol,"):
        symbols = []
        for row in csv.DictReader(io.StringIO(text)):
            symbol = (row.get("Symbol") or row.get("symbol") or "").strip().upper()
            if not symbol:
                continue
            symbols.append(symbol)
            names[symbol] = (row.get("Security") or row.get("security") or symbol).strip() or symbol
        return symbols, names
    symbols = []
    for line in text.splitlines():
        symbol = line.strip().upper()
        if symbol and not symbol.startswith("#"):
            symbols.append(symbol)
            names[symbol] = symbol
    return symbols, names


def _accept(ticker: str, year: int, tickers: set[str] | None, years: set[int] | None) -> bool:
    if tickers and ticker not in tickers:
        return False
    if years and year not in years:
        return False
    return True


def discover_local(input_dir: Path, tickers: set[str] | None, years: set[int] | None) -> list[dict]:
    records = {}

    def slot(ticker: str, year: int, source: str) -> dict | None:
        if not _accept(ticker, year, tickers, years):
            return None
        key = (ticker, year)
        return records.setdefault(
            key,
            {
                "ticker": ticker,
                "year": year,
                "income_statement": None,
                "cash_flow": None,
                "source": source,
            },
        )

    def absorb(payload, source: str) -> None:
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict):
                    absorb(item, source)
            return
        if not isinstance(payload, dict):
            return
        graph_like = "income_statement" in payload or "cash_flow" in payload or "cashflow" in payload
        income = payload.get("income_statement") if graph_like else None
        cash = payload.get("cash_flow", payload.get("cashflow")) if graph_like else None
        ticker = str(payload.get("ticker") or "").strip().upper()
        year_text = payload.get("year", payload.get("filing_year"))
        year_match = re.search(r"\d{4}", str(year_text)) if year_text is not None else None
        year = int(year_match.group(0)) if year_match else None
        if not graph_like and ("revenue" in payload or "profit" in payload):
            income = payload
        elif not graph_like and income is None and cash is None:
            cash = payload
        if (not ticker or year is None) and source:
            stub = FILE_STUB.fullmatch(Path(source).stem)
            if stub:
                ticker = ticker or stub.group(1).upper()
                year = year if year is not None else int(stub.group(2))
        if not ticker or year is None:
            return
        row = slot(ticker, year, source)
        if row is None:
            return
        if income is not None:
            row["income_statement"] = income
        if cash is not None:
            row["cash_flow"] = cash

    for path in sorted(input_dir.rglob("*.json")):
        if "output" in {part.lower() for part in path.parts}:
            continue
        name = path.name.lower()
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            print(f"Skipping unreadable JSON: {path}")
            continue
        if name in INCOME_FILES and path.parent.name.isdigit():
            row = slot(path.parent.parent.name.upper(), int(path.parent.name), str(path.parent))
            if row is not None:
                row["income_statement"] = payload
            continue
        if name in CASH_FILES and path.parent.name.isdigit():
            row = slot(path.parent.parent.name.upper(), int(path.parent.name), str(path.parent))
            if row is not None:
                row["cash_flow"] = payload
            continue
        absorb(payload, str(path))

    return [records[key] for key in sorted(records)]


def load_service_account_info(raw_value: str) -> dict:
    trimmed = raw_value.strip()
    if not trimmed:
        raise RuntimeError("FIREBASE_SERVICE_ACCOUNT_JSON is empty.")
    path = Path(trimmed)
    try:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8-sig"))
        if trimmed.startswith("{"):
            return json.loads(trimmed)
        return json.loads(base64.b64decode(trimmed).decode("utf-8"))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            "Could not read Firebase credentials. Set FIREBASE_SERVICE_ACCOUNT_JSON to a file path, raw JSON, or base64 JSON."
        ) from exc


def open_clients(service_account_value: str | None):
    try:
        from google.cloud import firestore, storage
        from google.oauth2 import service_account
    except ImportError as exc:
        raise RuntimeError(
            "Firestore reads need google-cloud-firestore and google-cloud-storage. Install requirements.txt."
        ) from exc

    raw = (
        service_account_value
        or os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
        or os.getenv("FIREBASE_SERVICE_ACCOUNT")
    )
    project = os.getenv("GCP_PROJECT_ID") or "funwai-resume"
    if raw:
        info = load_service_account_info(raw)
        credentials = service_account.Credentials.from_service_account_info(info)
        project = project or info.get("project_id")
        return (
            firestore.Client(project=project, credentials=credentials),
            storage.Client(project=project, credentials=credentials),
        )
    return firestore.Client(project=project), storage.Client(project=project)


def _download_json(storage_client, gs_path: str):
    if not isinstance(gs_path, str) or not gs_path.startswith("gs://"):
        raise RuntimeError(f"Storage path is not a gs:// URI: {gs_path}")
    bucket_name, _, object_path = gs_path[5:].partition("/")
    blob = storage_client.bucket(bucket_name).blob(object_path)
    return json.loads(blob.download_as_text(encoding="utf-8"))


def _statement_from_doc(doc, storage_client):
    if not doc.exists:
        return None
    data = doc.to_dict() or {}
    gs_path = data.get("storageGsPath")
    if gs_path:
        try:
            return _download_json(storage_client, gs_path)
        except Exception:
            return _download_json(storage_client, gs_path)
    if any(key in data for key in ("revenue", "profit", "expenses")):
        return data
    return None


def list_filing_years(db, ticker: str) -> list[int]:
    years = []
    filings = db.collection("companies").document(ticker).collection("filings").stream()
    for doc in filings:
        match = FILING_ID.fullmatch(doc.id)
        if match:
            years.append(int(match.group(1)))
    return sorted(set(years))


def fetch_firestore_job(db, storage_client, ticker: str, year: int) -> dict:
    statements = (
        db.collection("companies")
        .document(ticker)
        .collection("filings")
        .document(f"{year}_10K")
        .collection("statements")
    )
    income = _statement_from_doc(statements.document("incomeStatement").get(), storage_client)
    cash = _statement_from_doc(statements.document("cashFlow").get(), storage_client)
    return {
        "ticker": ticker,
        "year": year,
        "income_statement": income,
        "cash_flow": cash,
        "source": f"firestore:{ticker}/{year}_10K",
    }


def discover_firestore(tickers: list[str], years: set[int] | None, service_account: str | None) -> list[dict]:
    db, storage_client = open_clients(service_account)
    jobs = []
    for ticker in tickers:
        chosen = sorted(years) if years else list_filing_years(db, ticker)
        if not chosen:
            jobs.append(
                {
                    "ticker": ticker,
                    "year": None,
                    "income_statement": None,
                    "cash_flow": None,
                    "source": f"firestore:{ticker}",
                }
            )
            continue
        for year in chosen:
            jobs.append(fetch_firestore_job(db, storage_client, ticker, year))
    return jobs


def figure_for(graph: dict, statement: str, title: str):
    import plotly.graph_objects as go

    links = [link for link in graph["links"] if link["statement"] == statement]
    if not links:
        return None
    used = {link["source"] for link in links} | {link["target"] for link in links}
    nodes = [node for node in graph["nodes"] if node["id"] in used]
    stages = sorted({node["stage"] for node in nodes})
    x_of = {
        stage: 0.02 + (0.96 * index / max(len(stages) - 1, 1))
        for index, stage in enumerate(stages)
    }
    by_stage: dict[int, list] = {stage: [] for stage in stages}
    for node in nodes:
        by_stage[node["stage"]].append(node)
    ordered = []
    positions = {}
    for stage in stages:
        group = sorted(by_stage[stage], key=lambda node: (GROUP_ORDER.get(node["group"], 9), node["label"]))
        count = len(group)
        for index, node in enumerate(group):
            positions[node["id"]] = (x_of[stage], (index + 1) / (count + 1))
            ordered.append(node)

    index_of = {node["id"]: index for index, node in enumerate(ordered)}
    node_colors = [NODE_COLORS.get(node["group"], NODE_COLORS["other"]) for node in ordered]
    labels = []
    full_labels = []
    for node in ordered:
        short = SHORT_LABELS.get(node["label"], node["label"])
        if node.get("inferred"):
            short = f"{short} (inferred)"
        labels.append(f"{short}<br>{money(node['value'])}")
        full_labels.append(node["label"])
    link_colors = []
    for link in links:
        source = next(node for node in ordered if node["id"] == link["source"])
        link_colors.append(hex_rgba(NODE_COLORS.get(source["group"], NODE_COLORS["other"]), 0.4))

    figure = go.Figure(
        data=[
            go.Sankey(
                arrangement="fixed",
                node=dict(
                    pad=22,
                    thickness=14,
                    line=dict(color="rgba(14,43,77,0.25)", width=0.4),
                    label=labels,
                    customdata=full_labels,
                    color=node_colors,
                    x=[positions[node["id"]][0] for node in ordered],
                    y=[positions[node["id"]][1] for node in ordered],
                    hovertemplate="%{customdata}<br>%{label}<extra></extra>",
                ),
                link=dict(
                    source=[index_of[link["source"]] for link in links],
                    target=[index_of[link["target"]] for link in links],
                    value=[link["value"] for link in links],
                    color=link_colors,
                    customdata=[money(link["value"]) for link in links],
                    hovertemplate="%{source.label} → %{target.label}<br>%{customdata}<extra></extra>",
                ),
            )
        ]
    )
    figure.update_layout(
        title=dict(text=title, font=dict(size=18, color="#0E2B4D")),
        font=dict(size=12, color="#0E2B4D"),
        paper_bgcolor="#FCFFFF",
        plot_bgcolor="#FCFFFF",
        height=min(1000, max(460, int((34 * len(ordered) + 180) * 0.82))),
        margin=dict(l=12, r=12, t=36, b=8),
    )
    return figure


def write_html(path: Path, title: str, graph: dict, validation: dict, embed_plotly: bool) -> None:
    import plotly.graph_objects as go  # noqa: F401  (import error surfaces here if plotly is missing)

    sections = []
    include_js = True
    for statement, heading in (( "income", "Income statement" ), ( "cash_flow", "Cash flow" )):
        figure = figure_for(graph, statement, f"{title} — {heading}")
        if figure is None:
            sections.append(f"<section><h2>{escape(heading)}</h2><p>No flow was drawn for this statement.</p></section>")
            continue
        sections.append(
            "<section><h2>"
            + escape(heading)
            + "</h2>"
            + figure.to_html(full_html=False, include_plotlyjs="inline" if embed_plotly and include_js else ("cdn" if include_js else False))
            + "</section>"
        )
        include_js = False

    failures = [check for check in validation["checks"] if check["status"] == "fail"]
    warnings = [check for check in validation["checks"] if check["status"] == "warning"]
    notes = graph.get("notes") or []
    status = "Passed" if validation["ok"] and not warnings else ("Needs review" if validation["ok"] else "Failed")
    status_class = "ok" if validation["ok"] and not warnings else ("warn" if validation["ok"] else "bad")
    items = []
    for check in failures + warnings:
        items.append(f"<li class='{escape(check['status'])}'>{escape(check['message'])}</li>")
    for note in notes:
        items.append(f"<li>{escape(note)}</li>")
    summary = validation["summary"]
    detail = "".join(items) or "<li>No notes.</li>"
    document = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{escape(title)}</title>
  <style>
    body {{ margin: 0; font-family: Georgia, "Times New Roman", serif; background: #FCFFFF; color: #0E2B4D; }}
    main {{ max-width: 1200px; margin: 0 auto; padding: 12px 16px 20px; }}
    h1 {{ font-size: 1.35rem; margin: 0 0 0.15rem; }}
    .status {{ display: inline-block; padding: 0.2rem 0.6rem; border-radius: 999px; font-family: Arial, sans-serif; font-size: 0.85rem; }}
    .ok {{ background: #E5F4EA; color: #1E6B3A; }}
    .warn {{ background: #FFF4DE; color: #8A5A00; }}
    .bad {{ background: #FDE8E4; color: #8E2F23; }}
    section {{ margin-top: 0.6rem; }}
    h2 {{ margin: 0 0 0.35rem; font-size: 1.05rem; }}
    ul {{ line-height: 1.45; }}
  </style>
</head>
<body>
  <main>
    <h1>{escape(title)}</h1>
    <p><span class="status {status_class}">{status}</span>
       {summary["pass"]} passed, {summary["fail"]} failed, {summary["warning"]} warnings.</p>
    {''.join(sections)}
    <section>
      <h2>Reconciliation</h2>
      <ul>{detail}</ul>
    </section>
  </main>
</body>
</html>
"""
    path.write_text(document, encoding="utf-8")


def generate_job(job: dict, output_dir: Path, company_names: dict[str, str], tolerance: float, embed_plotly: bool, json_only: bool) -> dict:
    ticker = job["ticker"]
    year = job["year"]
    label = f"{ticker} {year}" if year is not None else ticker
    if not job.get("income_statement") and not job.get("cash_flow"):
        print(f"{label} missing")
        return {"ticker": ticker, "year": year, "status": "missing", "source": job.get("source")}

    graph = statements_to_sankey(
        job.get("income_statement"),
        job.get("cash_flow"),
        ticker=ticker,
        year=year,
    )
    validation = validate_sankey(
        graph,
        job.get("income_statement"),
        job.get("cash_flow"),
        tolerance=tolerance,
    )
    folder = output_dir / ticker / str(year)
    folder.mkdir(parents=True, exist_ok=True)
    graph_path = folder / "sankey.json"
    validation_path = folder / "validation.json"
    graph_path.write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    validation_path.write_text(json.dumps(validation, indent=2) + "\n", encoding="utf-8")
    html_path = None
    if not json_only:
        company = company_names.get(ticker, ticker)
        title = f"{company} ({ticker}) {year}"
        html_path = folder / "sankey.html"
        write_html(html_path, title, graph, validation, embed_plotly)

    failures = [check["message"] for check in validation["checks"] if check["status"] == "fail"]
    warnings = [check["message"] for check in validation["checks"] if check["status"] == "warning"]
    status = "ok" if validation["ok"] else "failed"
    print(f"{label} {status}")
    return {
        "ticker": ticker,
        "year": year,
        "status": status,
        "ok": validation["ok"],
        "source": job.get("source"),
        "json": str(graph_path),
        "validation": str(validation_path),
        "html": str(html_path) if html_path else None,
        "failures": failures,
        "warnings": warnings,
    }


def upload_diagram(bucket, db, result: dict) -> str | None:
    """Upload one ticker-year diagram and point the filing document at it."""
    from google.cloud import firestore

    ticker = result.get("ticker")
    year = result.get("year")
    if not ticker or year is None or result.get("status") in {"missing", "error"}:
        return None

    uploaded = {}
    for key, local_path, content_type in (
        ("html", result.get("html"), "text/html; charset=utf-8"),
        ("json", result.get("json"), "application/json; charset=utf-8"),
        ("validation", result.get("validation"), "application/json; charset=utf-8"),
    ):
        if not local_path:
            continue
        path = Path(local_path)
        if not path.is_file():
            continue
        object_path = f"filings/{ticker}/{year}/sankey/{path.name}"
        blob = bucket.blob(object_path)
        blob.upload_from_filename(str(path), content_type=content_type)
        uploaded[key] = f"gs://{bucket.name}/{object_path}"
        uploaded[f"{key}Object"] = object_path

    if not uploaded:
        return None

    filing_ref = db.collection("companies").document(ticker).collection("filings").document(f"{year}_10K")
    filing_ref.set(
        {
            "ticker": ticker,
            "year": int(year),
            "type": "10-K",
            "updatedAt": firestore.SERVER_TIMESTAMP,
        },
        merge=True,
    )
    diagram_path = uploaded.get("html") or uploaded.get("json")
    diagram_object = uploaded.get("htmlObject") or uploaded.get("jsonObject")
    filing_ref.collection("statements").document("sankey").set(
        {
            "statementType": "sankey",
            "storageGsPath": diagram_path,
            "storageObject": diagram_object,
            "htmlGsPath": uploaded.get("html"),
            "jsonGsPath": uploaded.get("json"),
            "validationGsPath": uploaded.get("validation"),
            "ok": result.get("ok"),
            "updatedAt": firestore.SERVER_TIMESTAMP,
        },
        merge=True,
    )
    return diagram_path


def upload_batch_report(bucket, report_path: Path) -> str:
    object_path = "sankey/batch_report.json"
    blob = bucket.blob(object_path)
    blob.upload_from_filename(str(report_path), content_type="application/json; charset=utf-8")
    return f"gs://{bucket.name}/{object_path}"


def parse_symbol_list(text: str | None) -> set[str] | None:
    if not text:
        return None
    symbols = {part.strip().upper() for part in text.split(",") if part.strip()}
    return symbols or None


def parse_year_list(text: str | None) -> set[int] | None:
    if not text:
        return None
    years = set()
    for part in text.split(","):
        part = part.strip()
        if part:
            years.add(int(part))
    return years or None


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a Sankey diagram for each ticker and year.")
    parser.add_argument("--input-dir", type=Path, help="Folder of local statement JSON files.")
    parser.add_argument("--from-firestore", action="store_true", help="Read statements from Firestore and Firebase Storage.")
    parser.add_argument("--tickers", help="Comma-separated tickers. Firestore defaults to all_SP500_companies.csv.")
    parser.add_argument("--years", help="Comma-separated filing years. Defaults to every year that is available.")
    parser.add_argument("--tickers-file", type=Path, default=DEFAULT_TICKERS, help="CSV or text file of tickers.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--limit", type=int, default=0, help="Stop after this many ticker-year pairs. 0 means no limit.")
    parser.add_argument("--tolerance", type=float, default=1.0, help="Dollar tolerance used by the validator.")
    parser.add_argument("--service-account", help="Firebase service account file, raw JSON, or base64 JSON.")
    parser.add_argument("--to-firebase", action="store_true", help="Upload each diagram to Firebase Storage and record it on the filing.")
    parser.add_argument("--bucket", help="Firebase Storage bucket. Defaults to GCP_STORAGE_BUCKET or the project bucket.")
    parser.add_argument("--json-only", action="store_true", help="Write sankey.json and validation.json without HTML.")
    parser.add_argument("--embed-plotly", action="store_true", help="Embed Plotly in each HTML file instead of loading it from a CDN.")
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
    else:
        input_dir = args.input_dir
        if input_dir is None:
            default_input = SCRIPT_DIR / "input"
            if default_input.exists() and any(default_input.rglob("*.json")):
                input_dir = default_input
            else:
                parser.error("Pass --input-dir with statement JSON, or pass --from-firestore.")
        if not input_dir.exists():
            parser.error(f"Input folder does not exist: {input_dir}")
        jobs = discover_local(input_dir, tickers, years)

    if args.limit and args.limit > 0:
        jobs = jobs[: args.limit]
    if not jobs:
        print("No ticker-year statements matched.")
        raise SystemExit(2)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    html_error = None
    for job in jobs:
        try:
            results.append(
                generate_job(
                    job,
                    args.output_dir,
                    names,
                    args.tolerance,
                    args.embed_plotly,
                    args.json_only,
                )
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
                print(f"{job['ticker']} {job['year']} error: {exc}")
                results.append({"ticker": job["ticker"], "year": job["year"], "status": "error", "ok": False, "failures": [str(exc)]})
        except Exception as exc:
            print(f"{job['ticker']} {job['year']} error: {exc}")
            results.append(
                {
                    "ticker": job["ticker"],
                    "year": job["year"],
                    "status": "error",
                    "ok": False,
                    "failures": [str(exc)],
                }
            )

    counts = {"ok": 0, "failed": 0, "missing": 0, "error": 0}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "output_dir": str(args.output_dir),
        "counts": counts,
        "diagrams": results,
    }
    report_path = args.output_dir / "batch_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    firebase_report = None
    if args.to_firebase:
        try:
            db, storage_client = open_clients(args.service_account)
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
            firebase_report = f"gs://{bucket.name}/sankey/batch_report.json"
            report["firebase_report"] = firebase_report
            report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            upload_batch_report(bucket, report_path)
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
