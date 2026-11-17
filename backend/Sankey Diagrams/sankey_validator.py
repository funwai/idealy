"""
Check that a Sankey graph balances and that the underlying statements tie.

Structural checks:
- link values are positive
- every link points at a real node
- a node with both inflows and outflows receives as much as it sends

Statement checks compare the reported figures, not the filled-in ones:
- Revenue - Cost of Revenue = Gross Profit
- Gross Profit - operating expenses = Operating Income
- Operating Income + interest income - interest expense + other income = Income Before Tax
- Income Before Tax - income tax = Net Income
- Opening cash + change in cash = ending cash
- Operating + investing + financing cash explains the change, aside from
  foreign exchange and other lines the extract does not store

Usage:
    python sankey_validator.py sankey.json
    python sankey_validator.py sankey.json --statements statements.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sankey_generator import CF_BEGIN, CF_END, TOLERANCE, extract_reported, unwrap_payload

INCOME = "income"
CASH = "cash_flow"
LARGE_ABSOLUTE = 1_000_000.0
LARGE_SHARE = 0.02

INCOME_NODE_LABELS = {
    "total_revenue": "Total Revenue",
    "gross_profit": "Gross Profit",
    "operating_income": "Operating Income",
    "income_before_tax": "Income Before Tax",
    "net_income": "Net Income",
}
LOSS_NODE_LABELS = {
    "gross_profit": "Gross loss",
    "operating_income": "Operating loss",
    "income_before_tax": "Pre-tax loss",
    "net_income": "Net loss",
}
PLUG_STAGE_CHECKS = {
    "revenue": "gross_profit_identity",
    "gross profit": "operating_income_identity",
    "operating income": "pretax_identity",
    "pretax income": "net_income_identity",
}


def _near(left: float, right: float, tolerance: float) -> bool:
    return abs(left - right) <= tolerance


def _check(checks: list[dict], name: str, status: str, message: str, difference: float | None = None) -> None:
    item = {"name": name, "status": status, "message": message}
    if difference is not None:
        item["difference"] = difference
    checks.append(item)


def _money(value: float) -> str:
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


def _reported_from_graph(graph: dict, income_statement, cash_flow) -> dict:
    if income_statement is not None or cash_flow is not None:
        return extract_reported(income_statement, cash_flow)
    reported = graph.get("reported")
    if isinstance(reported, dict) and "income" in reported and "cash_flow" in reported:
        return reported
    return {"income": {}, "cash_flow": {}}


def _check_structure(graph: dict, tolerance: float, checks: list[dict]) -> None:
    nodes = graph.get("nodes") or []
    links = graph.get("links") or []
    seen = {}
    duplicate = False
    for node in nodes:
        node_id_ = node.get("id")
        if node_id_ in seen:
            duplicate = True
            _check(checks, "unique_node_ids", "fail", f"Node id {node_id_} is repeated.")
        seen[node_id_] = node
    if nodes and not duplicate:
        _check(checks, "unique_node_ids", "pass", "Every node id is unique.")

    incoming = {node_id_: 0.0 for node_id_ in seen}
    outgoing = {node_id_: 0.0 for node_id_ in seen}
    dangling = False
    negative = False
    for link in links:
        value = link.get("value")
        if not isinstance(value, (int, float)) or value <= tolerance:
            negative = True
            _check(checks, "positive_links", "fail", f"Link {link.get('source')} -> {link.get('target')} is not a positive flow.")
        source = link.get("source")
        target = link.get("target")
        if source not in seen or target not in seen:
            dangling = True
            _check(checks, "link_endpoints", "fail", f"Link {source} -> {target} points at a missing node.")
            continue
        if isinstance(value, (int, float)) and value > 0:
            incoming[target] += float(value)
            outgoing[source] += float(value)
    if links and not negative:
        _check(checks, "positive_links", "pass", "Every link is a positive flow.")
    if links and not dangling:
        _check(checks, "link_endpoints", "pass", "Every link joins two nodes in the diagram.")

    broken = []
    for node_id_, node in seen.items():
        total_in = incoming.get(node_id_, 0.0)
        total_out = outgoing.get(node_id_, 0.0)
        if total_in > tolerance and total_out > tolerance and not _near(total_in, total_out, tolerance):
            broken.append(
                f"{node.get('label')} receives {_money(total_in)} and sends {_money(total_out)}."
            )
        stored = node.get("value")
        expected = total_in if total_in >= total_out else total_out
        if isinstance(stored, (int, float)) and not _near(float(stored), expected, tolerance):
            broken.append(f"{node.get('label')} is labeled {_money(float(stored))} but the links sum to {_money(expected)}.")
    if nodes and not broken:
        _check(checks, "node_conservation", "pass", "Every intermediate node receives as much as it sends.")
    for message in broken:
        _check(checks, "node_conservation", "fail", message)


def _check_identity(checks, name, description, actual, expected, tolerance):
    difference = actual - expected
    if _near(actual, expected, tolerance):
        _check(checks, name, "pass", description, difference)
    else:
        _check(
            checks,
            name,
            "fail",
            f"{description} Off by {_money(difference)}.",
            difference,
        )


def _reference_amount(income: dict, cash: dict) -> float:
    for value in (
        income.get("total_revenue"),
        income.get("gross_profit"),
        income.get("operating_income"),
        cash.get("end"),
        cash.get("change"),
    ):
        if isinstance(value, (int, float)) and abs(value) > TOLERANCE:
            return abs(float(value))
    return LARGE_ABSOLUTE


def _is_large(amount: float, reference: float) -> bool:
    return abs(amount) > max(LARGE_ABSOLUTE, LARGE_SHARE * reference)


def _check_income(income: dict, tolerance: float, reference: float, checks: list[dict]) -> None:
    revenue = income.get("total_revenue")
    cost = income.get("cost_of_revenue")
    gross = income.get("gross_profit")
    if None not in (revenue, cost, gross):
        _check_identity(
            checks,
            "gross_profit_identity",
            "Gross Profit equals Total Revenue minus Cost of Revenue.",
            gross,
            revenue - cost,
            tolerance,
        )
    else:
        missing = [label for label, value in (("Total Revenue", revenue), ("Cost of Revenue", cost), ("Gross Profit", gross)) if value is None]
        _check(checks, "gross_profit_identity", "skip", "Not checked because these lines are blank: " + ", ".join(missing) + ".")

    operating_expenses = income.get("operating_expenses")
    operating_income = income.get("operating_income")
    if None not in (gross, operating_expenses, operating_income):
        _check_identity(
            checks,
            "operating_income_identity",
            "Operating Income equals Gross Profit minus operating expenses.",
            operating_income,
            gross - operating_expenses,
            tolerance,
        )
    else:
        _check(checks, "operating_income_identity", "skip", "Gross profit, operating expenses, or operating income is blank.")

    named = [
        income.get("research_and_development"),
        income.get("sales_and_marketing"),
        income.get("general_and_administrative"),
    ]
    positive_named = [value for value in named if isinstance(value, (int, float)) and value > TOLERANCE]
    if operating_expenses is not None and positive_named and sum(positive_named) > operating_expenses + tolerance:
        _check(
            checks,
            "operating_expense_overlap",
            "warning",
            "Named operating expenses add up to more than the reported total, so they are not separate flows.",
            sum(positive_named) - operating_expenses,
        )

    pretax = income.get("income_before_tax")
    interest_income = income.get("interest_income")
    interest_expense = income.get("interest_expense")
    other_income = income.get("other_income")
    if None not in (operating_income, pretax):
        missing = [
            label
            for label, value in (
                ("Interest Income", interest_income),
                ("Interest Expense", interest_expense),
                ("Other Income", other_income),
            )
            if value is None
        ]
        expected = operating_income + (interest_income or 0.0) - (interest_expense or 0.0) + (other_income or 0.0)
        difference = pretax - expected
        if not missing:
            _check_identity(
                checks,
                "pretax_identity",
                "Income Before Tax equals operating income plus the non-operating lines.",
                pretax,
                expected,
                tolerance,
            )
        elif _near(pretax, expected, tolerance):
            _check(checks, "pretax_identity", "pass", "Income Before Tax ties to operating income. Blank non-operating lines were not needed.", difference)
        else:
            status = "warning" if _is_large(difference, reference) else "info"
            _check(
                checks,
                "pretax_identity",
                status,
                f"Income Before Tax and Operating Income differ by {_money(difference)}. Blank lines: {', '.join(missing)}.",
                difference,
            )
    else:
        _check(checks, "pretax_identity", "skip", "Operating income or income before tax is blank.")

    tax = income.get("income_tax_expense")
    net_income = income.get("net_income")
    if None not in (pretax, tax, net_income):
        _check_identity(
            checks,
            "net_income_identity",
            "Net Income equals Income Before Tax minus income tax.",
            net_income,
            pretax - tax,
            tolerance,
        )
    else:
        _check(checks, "net_income_identity", "skip", "Income before tax, income tax, or net income is blank.")


def _check_cash(cash: dict, tolerance: float, checks: list[dict]) -> None:
    begin, change, end = cash.get("begin"), cash.get("change"), cash.get("end")
    if None not in (begin, change, end):
        _check_identity(
            checks,
            "cash_balance_identity",
            "Ending cash equals opening cash plus the change in cash.",
            end,
            begin + change,
            tolerance,
        )
    else:
        _check(checks, "cash_balance_identity", "skip", "Opening cash, the change in cash, or ending cash is blank.")

    operating, investing, financing = cash.get("operating"), cash.get("investing"), cash.get("financing")
    if None not in (operating, investing, financing, change):
        explained = operating + investing + financing
        difference = change - explained
        if _near(change, explained, tolerance):
            _check(checks, "cash_change_identity", "pass", "The change in cash equals operating, investing, and financing cash flow.", difference)
        else:
            _check(
                checks,
                "cash_change_identity",
                "info",
                f"Operating, investing, and financing cash flow differ from the change in cash by {_money(difference)}. The diagram shows that remainder as foreign exchange and other items.",
                difference,
            )
    else:
        _check(checks, "cash_change_identity", "skip", "A cash-flow section or the change in cash is blank.")


def _check_drawn_totals(graph: dict, income: dict, cash: dict, tolerance: float, checks: list[dict]) -> None:
    values = {}
    for node in graph.get("nodes") or []:
        values[(node.get("statement"), node.get("label"))] = node.get("value")

    for key, label in INCOME_NODE_LABELS.items():
        reported = income.get(key)
        if not isinstance(reported, (int, float)) or abs(reported) <= tolerance:
            continue
        expected_label = label if reported > 0 else LOSS_NODE_LABELS[key]
        actual = values.get((INCOME, expected_label))
        if actual is None:
            continue
        if not _near(float(actual), abs(float(reported)), tolerance):
            _check(
                checks,
                "drawn_totals",
                "fail",
                f"{expected_label} is drawn as {_money(float(actual))} instead of {_money(abs(float(reported)))}.",
                float(actual) - abs(float(reported)),
            )
    for key, label in (("begin", CF_BEGIN), ("end", CF_END)):
        reported = cash.get(key)
        actual = values.get((CASH, label))
        if not isinstance(reported, (int, float)) or actual is None or reported <= tolerance:
            continue
        if not _near(float(actual), float(reported), tolerance):
            _check(
                checks,
                "drawn_totals",
                "fail",
                f"{label} is drawn as {_money(float(actual))} instead of {_money(float(reported))}.",
                float(actual) - float(reported),
            )
    if not any(check["name"] == "drawn_totals" and check["status"] == "fail" for check in checks):
        _check(checks, "drawn_totals", "pass", "Drawn totals match the reported figures they represent.")


def _check_plugs(graph: dict, checks: list[dict], reference: float) -> None:
    status_by_name = {}
    for check in checks:
        status_by_name.setdefault(check["name"], check["status"])
    plugs = graph.get("plugs") or []
    if not plugs:
        _check(checks, "balancing_flows", "pass", "No balancing flow was needed.")
        return
    for plug in plugs:
        label = str(plug.get("label") or "Balancing flow")
        amount = float(plug.get("amount") or 0.0)
        stage_name = label[label.rfind("(") + 1 : -1] if label.endswith(")") else ""
        related = PLUG_STAGE_CHECKS.get(stage_name)
        related_status = status_by_name.get(related) if related else None
        if related_status == "fail":
            status = "info"
            message = f"{label} of {_money(amount)} keeps the diagram balanced where the reported lines do not tie."
        elif label == "Cash reconciliation":
            if status_by_name.get("cash_balance_identity") == "fail":
                status = "info"
                message = f"{label} of {_money(amount)} keeps the cash diagram balanced."
            else:
                status = "warning" if _is_large(amount, reference) else "info"
                message = f"{label} of {_money(amount)} closes a gap in the cash-flow lines."
        elif label.startswith("Balancing "):
            status = "warning" if _is_large(amount, reference) else "info"
            message = f"{label} of {_money(amount)} closes a gap between reported lines."
        else:
            status = "info"
            message = f"{label} of {_money(amount)} is the part of a reported total the named lines do not explain."
        _check(checks, "balancing_flows", status, message, amount)


def validate_sankey(graph: dict, income_statement=None, cash_flow=None, tolerance: float = TOLERANCE) -> dict:
    """Return a pass/fail report for one Sankey graph."""
    if not isinstance(graph, dict):
        raise TypeError("A Sankey graph must be a JSON object.")
    reported = _reported_from_graph(graph, income_statement, cash_flow)
    income = reported.get("income") or {}
    cash = reported.get("cash_flow") or {}
    checks: list[dict] = []
    _check_structure(graph, tolerance, checks)
    reference = _reference_amount(income, cash)
    if any(value is not None for value in income.values()):
        _check_income(income, tolerance, reference, checks)
    if any(value is not None for value in cash.values()):
        _check_cash(cash, tolerance, checks)
    _check_drawn_totals(graph, income, cash, tolerance, checks)
    _check_plugs(graph, checks, reference)

    inferred = graph.get("inferred") or {}
    if inferred:
        names = ", ".join(sorted(inferred))
        _check(checks, "inferred_lines", "info", f"These lines were filled from neighboring figures: {names}.")

    counts = {"pass": 0, "fail": 0, "warning": 0, "info": 0, "skip": 0}
    for check in checks:
        counts[check["status"]] = counts.get(check["status"], 0) + 1
    failures = [check["message"] for check in checks if check["status"] == "fail"]
    return {
        "ok": not failures,
        "ticker": graph.get("ticker"),
        "year": graph.get("year"),
        "tolerance": tolerance,
        "checks": checks,
        "summary": counts,
    }


def _load_graph(payload: dict) -> dict:
    if isinstance(payload, dict) and "nodes" in payload and "links" in payload:
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("graph"), dict):
        return payload["graph"]
    raise ValueError("JSON does not contain a Sankey graph.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Check that Sankey financial flows reconcile.")
    parser.add_argument("graph", type=Path, help="sankey.json from sankey_generator.py or sankey_batch.py.")
    parser.add_argument("--statements", type=Path, help="Original statement JSON. The graph's reported figures are used when this is omitted.")
    parser.add_argument("--tolerance", type=float, default=TOLERANCE, help="Dollar tolerance for ties. Default: 1.")
    args = parser.parse_args()

    payload = json.loads(args.graph.read_text(encoding="utf-8-sig"))
    graph = _load_graph(payload)
    income = cash = None
    if args.statements:
        income, cash, ticker, year = unwrap_payload(json.loads(args.statements.read_text(encoding="utf-8-sig")))
        graph = dict(graph)
        graph["ticker"] = graph.get("ticker") or ticker
        graph["year"] = graph.get("year") or year
    report = validate_sankey(graph, income, cash, tolerance=args.tolerance)
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
