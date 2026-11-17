"""
Convert a company's income statement and cash flow into Sankey nodes and links.

The income statement is the nested object stored from the 10-K extract:

    {
      "revenue": {"Total Revenue": ..., "Interest Income": ..., "Other Income": ...},
      "expenses": {"Cost of Revenue": ..., "Research & Development": ..., ...},
      "profit": {"Gross Profit": ..., "Operating Income": ..., ...},
      "shares": {...}   # per-share figures are not dollar flows, so they are omitted
    }

The cash flow is the flat object from the same extract (labels such as
"Cash from day-to-day business (Operating Cashflow)").

Link values are always positive. A loss, a cash outflow, or a gap in the
extracted lines is its own node so every intermediate node still balances.
Share counts are omitted. One missing bridge figure is filled only when the
other two reported figures determine it; filled figures are listed in
"inferred" and the originals stay in "reported".

Usage:
    python sankey_generator.py statements.json
    python sankey_generator.py statements.json -o sankey.json
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

TOLERANCE = 1.0

INCOME = "income"
CASH = "cash_flow"

CF_NET_INCOME = "Net profit (or loss if negative)"
CF_DEPRECIATION = "Depreciation (wear & tear on assets)"
CF_STOCK_COMP = "stock_comp"
CF_CHANGE_AR = "change_ar"
CF_CHANGE_INVENTORY = "change_inventory"
CF_CHANGE_AP = "change_ap"
CF_OPERATING = "Cash from day-to-day business (Operating Cashflow)"
CF_CAPEX = "Buying equipment/buildings (Capital Expenditure)"
CF_ACQUISITIONS = "acquisitions"
CF_ASSET_SALES = "asset_sales"
CF_INVESTMENTS_BOUGHT = "investments_purchase"
CF_INVESTMENTS_SOLD = "investments_maturity"
CF_INVESTING = "Cash from investments (Buying/Selling assets)"
CF_SHARE_ISSUANCE = "Money raised from issuing new shares"
CF_SHARE_BUYBACKS = "Money spent buying back shares of company"
CF_BORROWING = "Borrowed money (New loans or bonds)"
CF_REPAYMENTS = "Loan repayments"
CF_DIVIDENDS = "Dividends paid to shareholders"
CF_FINANCING = "Cash from investors and loans (Financing activities)"
CF_CHANGE = "Change in cash during the period"
CF_BEGIN = "Cash at the beginning of the period"
CF_END = "Cash remaining at the end of the period"

CF_DISPLAY = {
    CF_STOCK_COMP: "Share-based compensation",
    CF_CHANGE_AR: "Change in accounts receivable",
    CF_CHANGE_INVENTORY: "Change in inventory",
    CF_CHANGE_AP: "Change in accounts payable",
    CF_ACQUISITIONS: "Acquisitions",
    CF_ASSET_SALES: "Asset sales",
    CF_INVESTMENTS_BOUGHT: "Purchases of investments",
    CF_INVESTMENTS_SOLD: "Maturities and sales of investments",
}

# Signed cash-flow lines keep the sign stored on the statement.
# Payments are stored as positive amounts and leave cash.
# Proceeds are stored as positive amounts and enter cash.
OPERATING_DETAILS = (
    (CF_NET_INCOME, "signed"),
    (CF_DEPRECIATION, "signed"),
    (CF_STOCK_COMP, "signed"),
    (CF_CHANGE_AR, "signed"),
    (CF_CHANGE_INVENTORY, "signed"),
    (CF_CHANGE_AP, "signed"),
)
INVESTING_DETAILS = (
    (CF_CAPEX, "outflow"),
    (CF_ACQUISITIONS, "outflow"),
    (CF_ASSET_SALES, "inflow"),
    (CF_INVESTMENTS_BOUGHT, "outflow"),
    (CF_INVESTMENTS_SOLD, "inflow"),
)
FINANCING_DETAILS = (
    (CF_SHARE_ISSUANCE, "inflow"),
    (CF_SHARE_BUYBACKS, "outflow"),
    (CF_BORROWING, "inflow"),
    (CF_REPAYMENTS, "outflow"),
    (CF_DIVIDENDS, "outflow"),
)


def number(value):
    """Return a float, or None when the cell is empty or not numeric."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dict):
        for key in ("value", "amount", "val"):
            if key in value:
                return number(value[key])
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace("$", "").strip()
        if cleaned.lower() in {"", "n/a", "na", "none", "-", "null"}:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def node_id(statement: str, label: str) -> str:
    prefix = "income" if statement == INCOME else "cf"
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return f"{prefix}:{slug or 'node'}"


def _section(statement, name) -> dict:
    if not isinstance(statement, dict):
        return {}
    value = statement.get(name)
    return value if isinstance(value, dict) else {}


def _line(statement, section_name: str, label: str):
    return number(_section(statement, section_name).get(label))


def cash_value(statement, key: str):
    if not isinstance(statement, dict) or key not in statement:
        return None
    return number(statement.get(key))


def extract_reported(income_statement, cash_flow) -> dict:
    """Map statement JSON onto stable field names, without filling gaps."""
    income = income_statement if isinstance(income_statement, dict) else {}
    cash = cash_flow if isinstance(cash_flow, dict) else {}
    return {
        "income": {
            "total_revenue": _line(income, "revenue", "Total Revenue"),
            "advertising_revenue": _line(income, "revenue", "Advertising Revenue"),
            "interest_income": _line(income, "revenue", "Interest Income"),
            "other_income": _line(income, "revenue", "Other Income"),
            "cost_of_revenue": _line(income, "expenses", "Cost of Revenue"),
            "research_and_development": _line(income, "expenses", "Research & Development"),
            "sales_and_marketing": _line(income, "expenses", "Sales & Marketing"),
            "general_and_administrative": _line(income, "expenses", "General & Administrative"),
            "operating_expenses": _line(income, "expenses", "Operating Expenses (Total)"),
            "interest_expense": _line(income, "expenses", "Interest Expense"),
            "income_tax_expense": _line(income, "expenses", "Income Tax Expense"),
            "gross_profit": _line(income, "profit", "Gross Profit"),
            "operating_income": _line(income, "profit", "Operating Income"),
            "income_before_tax": _line(income, "profit", "Income Before Tax"),
            "net_income": _line(income, "profit", "Net Income"),
        },
        "cash_flow": {
            "operating": cash_value(cash, CF_OPERATING),
            "investing": cash_value(cash, CF_INVESTING),
            "financing": cash_value(cash, CF_FINANCING),
            "change": cash_value(cash, CF_CHANGE),
            "begin": cash_value(cash, CF_BEGIN),
            "end": cash_value(cash, CF_END),
        },
    }


def coerce_year(year):
    if year is None or year == "":
        return None
    match = re.search(r"\d{4}", str(year))
    return int(match.group(0)) if match else None


def unwrap_payload(payload: dict) -> tuple[dict | None, dict | None, str | None, int | None]:
    """Accept an API response, a combined file, or a single statement object."""
    if not isinstance(payload, dict):
        raise TypeError("Financial statements must be a JSON object.")

    if any(key in payload for key in ("income_statement", "cash_flow", "cashflow")):
        income = payload.get("income_statement")
        cash = payload.get("cash_flow", payload.get("cashflow"))
        ticker = payload.get("ticker")
        year = payload.get("year", payload.get("filing_year"))
        return income, cash, ticker, coerce_year(year)

    if "revenue" in payload or "profit" in payload or "expenses" in payload:
        return payload, None, payload.get("ticker"), coerce_year(payload.get("year"))

    return None, payload, payload.get("ticker"), coerce_year(payload.get("year"))


class GraphBuilder:
    """Collects nodes and positive links for one company-year."""

    def __init__(self):
        self.nodes = {}
        self.links = []
        self.notes = []

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def add_node(self, node_id_: str, label: str, stage: int, group: str, statement: str, inferred: bool = False) -> str:
        existing = self.nodes.get(node_id_)
        if existing is None:
            node = {
                "id": node_id_,
                "label": label,
                "stage": stage,
                "group": group,
                "statement": statement,
            }
            if inferred:
                node["inferred"] = True
            self.nodes[node_id_] = node
        return node_id_

    def add_link(self, source: str, target: str, value: float, statement: str) -> None:
        if source not in self.nodes or target not in self.nodes:
            raise KeyError(f"Link {source} -> {target} uses a node that was not created.")
        if source == target or value <= TOLERANCE:
            return
        self.links.append(
            {
                "source": source,
                "target": target,
                "value": float(value),
                "statement": statement,
            }
        )

    def route(self, sources: list[dict], sinks: list[dict], statement: str, plug_source: dict, plug_sink: dict) -> None:
        """Send source dollars into sinks. A single balancing node closes any gap."""
        sources = [dict(item) for item in sources if item["amount"] > TOLERANCE]
        sinks = [dict(item) for item in sinks if item["amount"] > TOLERANCE]
        if not sources and not sinks:
            return

        source_total = sum(item["amount"] for item in sources)
        sink_total = sum(item["amount"] for item in sinks)
        if source_total - sink_total > TOLERANCE:
            extra = dict(plug_sink)
            extra["amount"] = source_total - sink_total
            sinks.append(extra)
        elif sink_total - source_total > TOLERANCE:
            extra = dict(plug_source)
            extra["amount"] = sink_total - source_total
            sources.append(extra)

        for item in sources + sinks:
            self.add_node(
                item["id"],
                item["label"],
                item["stage"],
                item["group"],
                statement,
                inferred=bool(item.get("inferred")),
            )

        sink_index = 0
        sink_left = sinks[0]["amount"] if sinks else 0.0
        for source in sources:
            remaining = source["amount"]
            while remaining > TOLERANCE and sink_index < len(sinks):
                take = min(remaining, sink_left)
                if take > TOLERANCE:
                    self.add_link(source["id"], sinks[sink_index]["id"], take, statement)
                remaining -= take
                sink_left -= take
                if sink_left <= TOLERANCE:
                    sink_index += 1
                    if sink_index < len(sinks):
                        sink_left = sinks[sink_index]["amount"]

    def finalize(self) -> tuple[list[dict], list[dict], list[dict]]:
        merged: dict[tuple, dict] = {}
        for link in self.links:
            key = (link["statement"], link["source"], link["target"])
            if key in merged:
                merged[key]["value"] += link["value"]
            else:
                merged[key] = dict(link)
        links = [link for link in merged.values() if link["value"] > TOLERANCE]

        incoming = {node_id_: 0.0 for node_id_ in self.nodes}
        outgoing = {node_id_: 0.0 for node_id_ in self.nodes}
        for link in links:
            incoming[link["target"]] += link["value"]
            outgoing[link["source"]] += link["value"]

        nodes = []
        plugs = []
        for node_id_, node in self.nodes.items():
            total_in = incoming[node_id_]
            total_out = outgoing[node_id_]
            value = total_in if total_in >= total_out else total_out
            if value <= TOLERANCE:
                continue
            node = dict(node)
            node["value"] = value
            nodes.append(node)
            if node["group"] == "reconciling":
                plugs.append(
                    {
                        "id": node["id"],
                        "label": node["label"],
                        "amount": value,
                        "statement": node["statement"],
                    }
                )

        used = {link["source"] for link in links} | {link["target"] for link in links}
        nodes = [node for node in nodes if node["id"] in used]
        nodes.sort(key=lambda node: (node["statement"], node["stage"], node["label"]))
        links.sort(key=lambda link: (link["statement"], link["source"], link["target"]))
        plugs.sort(key=lambda plug: (plug["statement"], plug["label"]))
        return nodes, links, plugs


def _party(statement: str, label: str, stage: int, group: str, amount: float, inferred: bool = False) -> dict:
    return {
        "id": node_id(statement, label),
        "label": label,
        "stage": stage,
        "group": group,
        "amount": float(amount),
        "inferred": inferred,
    }


def _plugs(statement: str, stage_name: str, source_stage: int, sink_stage: int) -> tuple[dict, dict]:
    source = _party(statement, f"Balancing inflow ({stage_name})", source_stage, "reconciling", 0.0)
    sink = _party(statement, f"Balancing outflow ({stage_name})", sink_stage, "reconciling", 0.0)
    return source, sink


def _fill(figures: dict, inferred: dict, notes: list[str], key: str, value: float | None, reason: str):
    if figures.get(key) is None and value is not None:
        figures[key] = value
        inferred[key] = value
        notes.append(reason)


def _complete_income(reported: dict) -> tuple[dict, dict, list[str]]:
    """Fill a bridge figure only when the other reported figures determine it."""
    figures = dict(reported)
    inferred = {}
    notes = []

    revenue = figures["total_revenue"]
    cost = figures["cost_of_revenue"]
    gross = figures["gross_profit"]
    if revenue is None and cost is not None and gross is not None:
        _fill(figures, inferred, notes, "total_revenue", cost + gross, "Total Revenue filled from Gross Profit + Cost of Revenue.")
    elif cost is None and revenue is not None and gross is not None:
        _fill(figures, inferred, notes, "cost_of_revenue", revenue - gross, "Cost of Revenue filled from Total Revenue - Gross Profit.")
    elif gross is None and revenue is not None and cost is not None:
        _fill(figures, inferred, notes, "gross_profit", revenue - cost, "Gross Profit filled from Total Revenue - Cost of Revenue.")

    if (
        figures["operating_expenses"] is None
        and figures["gross_profit"] is not None
        and figures["operating_income"] is not None
    ):
        _fill(
            figures,
            inferred,
            notes,
            "operating_expenses",
            figures["gross_profit"] - figures["operating_income"],
            "Operating expenses filled from Gross Profit - Operating Income.",
        )
    elif (
        figures["operating_expenses"] is None
        and None
        not in (
            figures["research_and_development"],
            figures["sales_and_marketing"],
            figures["general_and_administrative"],
        )
    ):
        _fill(
            figures,
            inferred,
            notes,
            "operating_expenses",
            figures["research_and_development"]
            + figures["sales_and_marketing"]
            + figures["general_and_administrative"],
            "Operating expenses filled from research, sales, and administrative lines.",
        )

    if (
        figures["operating_income"] is None
        and figures["gross_profit"] is not None
        and figures["operating_expenses"] is not None
    ):
        _fill(
            figures,
            inferred,
            notes,
            "operating_income",
            figures["gross_profit"] - figures["operating_expenses"],
            "Operating Income filled from Gross Profit - operating expenses.",
        )

    if (
        figures["income_before_tax"] is None
        and figures["net_income"] is not None
        and figures["income_tax_expense"] is not None
    ):
        _fill(
            figures,
            inferred,
            notes,
            "income_before_tax",
            figures["net_income"] + figures["income_tax_expense"],
            "Income Before Tax filled from Net Income + Income Tax Expense.",
        )
    elif figures["income_before_tax"] is None and figures["operating_income"] is not None and None not in (
        figures["interest_income"],
        figures["interest_expense"],
        figures["other_income"],
    ):
        _fill(
            figures,
            inferred,
            notes,
            "income_before_tax",
            figures["operating_income"]
            + figures["interest_income"]
            - figures["interest_expense"]
            + figures["other_income"],
            "Income Before Tax filled from operating income and the non-operating lines.",
        )

    if (
        figures["net_income"] is None
        and figures["income_before_tax"] is not None
        and figures["income_tax_expense"] is not None
    ):
        _fill(
            figures,
            inferred,
            notes,
            "net_income",
            figures["income_before_tax"] - figures["income_tax_expense"],
            "Net Income filled from Income Before Tax - Income Tax Expense.",
        )

    return figures, inferred, notes


def _signed_items(positive_label: str, negative_label: str, value, positive_group: str, negative_group: str):
    incomes = []
    expenses = []
    if value is None or abs(value) <= TOLERANCE:
        return incomes, expenses
    if value > 0:
        incomes.append((positive_label, value, positive_group))
    else:
        expenses.append((negative_label, abs(value), negative_group))
    return incomes, expenses


def _operating_items(figures: dict, notes: list[str]) -> tuple[list[tuple], list[tuple]]:
    """Return (incomes, expenses) that explain the step from gross profit to operating income."""
    total = figures["operating_expenses"]
    named = [
        ("Research & Development", figures["research_and_development"]),
        ("Sales & Marketing", figures["sales_and_marketing"]),
        ("General & Administrative", figures["general_and_administrative"]),
    ]
    present = [(label, value) for label, value in named if value is not None and abs(value) > TOLERANCE]
    if any(value < 0 for _, value in present):
        notes.append("A named operating expense is negative, so the diagram uses the operating-expense total.")
        present = []

    if total is None:
        return [], []

    if total < -TOLERANCE:
        return [("Operating expense credit", abs(total), "revenue")], []

    named_sum = sum(value for _, value in present if value > 0)
    if present and named_sum > total + TOLERANCE:
        notes.append(
            "Named operating expenses add up to more than the reported total, so the diagram uses the total only."
        )
        return [], [("Operating expenses", total, "expense")]

    expenses = [(label, value, "expense") for label, value in present if value > 0]
    remainder = total - named_sum
    if remainder > TOLERANCE:
        label = "Other operating expenses" if expenses else "Operating expenses"
        expenses.append((label, remainder, "expense"))
        missing = [label for label, value in named if value is None]
        if expenses and present and missing:
            notes.append("Operating expense lines left blank: " + ", ".join(missing) + ".")
        elif present:
            notes.append("Named operating expenses are below the reported total. The remainder is Other operating expenses.")
    return [], expenses


def _nonoperating_items(figures: dict) -> tuple[list[tuple], list[tuple]]:
    incomes, expenses = [], []
    for more, less in (
        _signed_items("Interest Income", "Interest Income", figures["interest_income"], "revenue", "expense"),
        _signed_items("Other Income", "Other expense", figures["other_income"], "revenue", "expense"),
        _signed_items("Interest Expense", "Interest Expense", -figures["interest_expense"], "revenue", "expense")
        if figures["interest_expense"] is not None
        else ([], []),
    ):
        incomes.extend(more)
        expenses.extend(less)
    return incomes, expenses


def _tax_items_plain(figures: dict) -> tuple[list[tuple], list[tuple]]:
    tax = figures["income_tax_expense"]
    if tax is None:
        return [], []
    if tax > TOLERANCE:
        return [], [("Income Tax Expense", tax, "expense")]
    if tax < -TOLERANCE:
        return [("Tax benefit", abs(tax), "revenue")], []
    return [], []


def _allocate(builder: GraphBuilder, *, left_amount: float, left, right_amount: float, right_label: str, right_stage: int, incomes, expenses, stage_name: str, loss_label: str, inferred_right: bool) -> float:
    """Allocate a positive result, or bridge onward from a loss already drawn."""
    plug_source, plug_sink = _plugs(INCOME, stage_name, left["stage"] if left else right_stage, right_stage)
    if left_amount > TOLERANCE and left is not None:
        sources = [dict(left, amount=left_amount)]
        sinks = []
        for label, amount, group in incomes:
            sources.append(_party(INCOME, label, left["stage"], group, amount))
        for label, amount, group in expenses:
            sinks.append(_party(INCOME, label, right_stage, group, amount))
        if right_amount > TOLERANCE:
            sinks.append(_party(INCOME, right_label, right_stage, "profit", right_amount, inferred=inferred_right))
        elif right_amount < -TOLERANCE:
            sources.append(_party(INCOME, loss_label, left["stage"], "loss", abs(right_amount)))
        builder.route(sources, sinks, INCOME, plug_source, plug_sink)
        return right_amount

    if left_amount >= -TOLERANCE:
        sources = [_party(INCOME, label, right_stage - 1, group, amount) for label, amount, group in incomes]
        sinks = [_party(INCOME, label, right_stage, group, amount) for label, amount, group in expenses]
        if right_amount > TOLERANCE:
            sinks.append(_party(INCOME, right_label, right_stage, "profit", right_amount, inferred=inferred_right))
        elif right_amount < -TOLERANCE:
            sources.append(_party(INCOME, loss_label, right_stage - 1, "loss", abs(right_amount)))
        if sources or sinks:
            builder.route(sources, sinks, INCOME, plug_source, plug_sink)
        return right_amount

    prior_loss = abs(left_amount)
    later_loss = abs(right_amount) if right_amount < 0 else 0.0
    if abs(right_amount - left_amount) <= TOLERANCE and not incomes and not expenses:
        builder.note(f"{right_label} matches the previous result, so no extra flow is added.")
        return right_amount

    sources = [_party(INCOME, label, right_stage - 1, group, amount) for label, amount, group in incomes]
    sinks = [_party(INCOME, label, right_stage, group, amount) for label, amount, group in expenses]
    if right_amount > TOLERANCE:
        sinks.append(_party(INCOME, right_label, right_stage, "profit", right_amount, inferred=inferred_right))
    if later_loss > prior_loss + TOLERANCE:
        sources.append(
            _party(INCOME, f"Further loss before {right_label}", right_stage - 1, "loss", later_loss - prior_loss)
        )
        builder.note(
            f"{right_label} is a larger loss than the previous line. "
            f"Only the additional {later_loss - prior_loss:,.0f} is drawn here."
        )
    elif prior_loss > later_loss + TOLERANCE:
        sinks.append(_party(INCOME, f"Recovered from prior loss before {right_label}", right_stage, "loss", prior_loss - later_loss))
    if sources or sinks:
        builder.route(sources, sinks, INCOME, plug_source, plug_sink)
    return right_amount


def _cost_items(cost):
    if cost is None or abs(cost) <= TOLERANCE:
        return [], []
    if cost > 0:
        return [], [("Cost of Revenue", cost, "expense")]
    return [("Cost of Revenue credit", abs(cost), "revenue")], []


def _profit_anchor(label: str, stage: int, amount: float, inferred: bool):
    if amount > TOLERANCE:
        return _party(INCOME, label, stage, "profit", amount, inferred=inferred)
    return None


def _add_income(builder: GraphBuilder, reported_income: dict) -> dict:
    figures, inferred, notes = _complete_income(reported_income)
    for text in notes:
        builder.note(text)
    if reported_income.get("advertising_revenue") is not None:
        builder.note("Advertising Revenue is part of Total Revenue, so it is not a second inflow.")

    left_amount = 0.0
    left = None
    connected = False
    revenue = figures["total_revenue"]
    gross = figures["gross_profit"]
    cost_incomes, cost_expenses = _cost_items(figures["cost_of_revenue"])

    if revenue is not None and revenue > TOLERANCE and (gross is not None or cost_incomes or cost_expenses):
        left = _party(INCOME, "Total Revenue", 0, "revenue", revenue, inferred="total_revenue" in inferred)
        left_amount = _allocate(
            builder,
            left_amount=revenue,
            left=left,
            right_amount=gross if gross is not None else 0.0,
            right_label="Gross Profit",
            right_stage=1,
            incomes=cost_incomes,
            expenses=cost_expenses,
            stage_name="revenue",
            loss_label="Gross loss",
            inferred_right="gross_profit" in inferred,
        )
        connected = True
        left = _profit_anchor("Gross Profit", 1, left_amount, "gross_profit" in inferred)
    elif gross is not None and abs(gross) > TOLERANCE:
        builder.note("Total Revenue is missing, so the flow starts at gross profit.")
        left_amount = gross
        connected = True
        left = _profit_anchor("Gross Profit", 1, gross, "gross_profit" in inferred)

    operating_income = figures["operating_income"]
    if connected and operating_income is not None:
        op_incomes, op_expenses = _operating_items(figures, builder.notes)
        left_amount = _allocate(
            builder,
            left_amount=left_amount,
            left=left if left_amount > TOLERANCE else None,
            right_amount=operating_income,
            right_label="Operating Income",
            right_stage=2,
            incomes=op_incomes,
            expenses=op_expenses,
            stage_name="gross profit",
            loss_label="Operating loss",
            inferred_right="operating_income" in inferred,
        )
        left = _profit_anchor("Operating Income", 2, left_amount, "operating_income" in inferred)
    elif connected:
        builder.note("Operating Income is missing, so the flow stops before non-operating lines.")
        connected = False
    elif operating_income is not None and gross is None and revenue is None:
        builder.note("The flow starts at Operating Income.")
        left_amount = operating_income
        connected = True
        left = _profit_anchor("Operating Income", 2, operating_income, "operating_income" in inferred)

    pretax = figures["income_before_tax"]
    nonoperating_present = any(
        figures[key] is not None for key in ("interest_income", "interest_expense", "other_income")
    )
    if connected and pretax is not None:
        nonop_incomes, nonop_expenses = _nonoperating_items(figures)
        left_amount = _allocate(
            builder,
            left_amount=left_amount,
            left=left if left_amount > TOLERANCE else None,
            right_amount=pretax,
            right_label="Income Before Tax",
            right_stage=3,
            incomes=nonop_incomes,
            expenses=nonop_expenses,
            stage_name="operating income",
            loss_label="Pre-tax loss",
            inferred_right="income_before_tax" in inferred,
        )
        left = _profit_anchor("Income Before Tax", 3, left_amount, "income_before_tax" in inferred)
    elif connected:
        if nonoperating_present:
            builder.note("Income Before Tax is missing, so non-operating lines were not drawn.")
        connected = False
    elif pretax is not None and operating_income is None and gross is None and not (revenue and revenue > TOLERANCE):
        builder.note("The flow starts at Income Before Tax.")
        left_amount = pretax
        connected = True
        left = _profit_anchor("Income Before Tax", 3, pretax, "income_before_tax" in inferred)

    if connected and figures["net_income"] is not None:
        tax_incomes, tax_expenses = _tax_items_plain(figures)
        _allocate(
            builder,
            left_amount=left_amount,
            left=left if left_amount > TOLERANCE else None,
            right_amount=figures["net_income"],
            right_label="Net Income",
            right_stage=4,
            incomes=tax_incomes,
            expenses=tax_expenses,
            stage_name="pretax income",
            loss_label="Net loss",
            inferred_right="net_income" in inferred,
        )
    elif connected and figures["net_income"] is None and figures["income_tax_expense"] is not None:
        builder.note("Net Income is missing, so income tax was not drawn.")

    if not any(node["statement"] == INCOME for node in builder.nodes.values()) and any(
        value is not None for value in reported_income.values()
    ):
        builder.note("The income statement does not have enough dollar lines to draw a flow.")
    for key, label in (
        ("total_revenue", "Total Revenue"),
        ("cost_of_revenue", "Cost of Revenue"),
        ("gross_profit", "Gross Profit"),
        ("operating_expenses", "Operating expenses"),
        ("operating_income", "Operating Income"),
        ("income_before_tax", "Income Before Tax"),
        ("net_income", "Net Income"),
    ):
        if key in inferred:
            node = builder.nodes.get(node_id(INCOME, label))
            if node is not None:
                node["inferred"] = True
    return inferred


def _detail_impacts(cash: dict, specs: tuple) -> list[tuple[str, float]]:
    impacts = []
    for key, kind in specs:
        value = cash_value(cash, key)
        if value is None or abs(value) <= TOLERANCE:
            continue
        label = CF_DISPLAY.get(key, key)
        if kind == "signed":
            impact = value
        elif kind == "inflow":
            impact = abs(value)
        else:
            impact = -abs(value)
        if abs(impact) > TOLERANCE:
            impacts.append((label, impact))
    return impacts


def _through_center(builder: GraphBuilder, center: dict, sources: list[dict], sinks: list[dict], stage_name: str) -> None:
    """Balance sources and sinks through one intermediate node."""
    sources = [item for item in sources if item["amount"] > TOLERANCE]
    sinks = [item for item in sinks if item["amount"] > TOLERANCE]
    plug_source, plug_sink = _plugs(CASH, stage_name, center["stage"], center["stage"] + 1)
    source_total = sum(item["amount"] for item in sources)
    sink_total = sum(item["amount"] for item in sinks)
    if source_total - sink_total > TOLERANCE:
        sinks = sinks + [dict(plug_sink, amount=source_total - sink_total)]
    elif sink_total - source_total > TOLERANCE:
        sources = sources + [dict(plug_source, amount=sink_total - source_total)]
    if not sources or not sinks:
        return

    # Every source dollar enters the center, and the same total leaves it.
    balanced_total = sum(item["amount"] for item in sources)
    entry_sink = dict(center, amount=balanced_total)
    builder.route(sources, [entry_sink], CASH, plug_source, plug_sink)
    exit_source = dict(center, amount=balanced_total)
    builder.route([exit_source], sinks, CASH, plug_source, plug_sink)


def _detail_party(label: str, amount: float, stage: int, other_label: str) -> dict:
    if label == other_label:
        group = "reconciling"
    elif stage >= 5:
        group = "expense"
    else:
        group = "cash"
    return _party(CASH, label, stage, group, amount)


def _add_cash_section(builder: GraphBuilder, *, label: str, detail_label: str, net: float, impacts: list[tuple[str, float]], other_label: str, pool: dict) -> None:
    """Draw a cash-flow section so the reported net keeps its own width."""
    positives = [(item_label, amount) for item_label, amount in impacts if amount > TOLERANCE]
    negatives = [(item_label, abs(amount)) for item_label, amount in impacts if amount < -TOLERANCE]
    explained = sum(amount for _, amount in positives) - sum(amount for _, amount in negatives)
    gap = net - explained
    draw_pos = list(positives)
    draw_neg = list(negatives)
    if gap > TOLERANCE:
        draw_pos.append((other_label, gap))
    elif gap < -TOLERANCE:
        draw_neg.append((other_label, abs(gap)))

    def place_pool() -> None:
        builder.add_node(pool["id"], pool["label"], pool["stage"], pool["group"], CASH)

    if net > TOLERANCE:
        net_node = _party(CASH, label, 2, "cash", net)
        if not positives and not negatives:
            place_pool()
            builder.add_node(net_node["id"], net_node["label"], net_node["stage"], net_node["group"], CASH)
            builder.add_link(net_node["id"], pool["id"], net, CASH)
            return
        bridge = _party(CASH, detail_label, 1, "cash", 0.0)
        sources = [_detail_party(item_label, amount, 0, other_label) for item_label, amount in draw_pos]
        sinks = [_detail_party(item_label, amount, 5, other_label) for item_label, amount in draw_neg]
        sinks.append(dict(net_node, amount=net))
        _through_center(builder, bridge, sources, sinks, other_label)
        place_pool()
        builder.add_link(net_node["id"], pool["id"], net, CASH)
        return

    if net < -TOLERANCE:
        net_node = _party(CASH, label, 4, "cash", abs(net))
        place_pool()
        builder.add_node(net_node["id"], net_node["label"], net_node["stage"], net_node["group"], CASH)
        builder.add_link(pool["id"], net_node["id"], abs(net), CASH)
        if not positives and not negatives:
            return
        bridge = _party(CASH, detail_label, 5, "cash", 0.0)
        sources = [_detail_party(item_label, amount, 4, other_label) for item_label, amount in draw_pos]
        sources.append(dict(net_node, amount=abs(net)))
        sinks = [_detail_party(item_label, amount, 6, other_label) for item_label, amount in draw_neg]
        _through_center(builder, bridge, sources, sinks, other_label)
        return

    if draw_pos or draw_neg:
        bridge = _party(CASH, detail_label, 1, "cash", 0.0)
        sources = [_detail_party(item_label, amount, 0, other_label) for item_label, amount in draw_pos]
        sinks = [_detail_party(item_label, amount, 5, other_label) for item_label, amount in draw_neg]
        _through_center(builder, bridge, sources, sinks, other_label)


def _complete_cash(reported: dict) -> tuple[dict, dict, list[str]]:
    figures = dict(reported)
    inferred = {}
    notes = []
    begin, end, change = figures["begin"], figures["end"], figures["change"]
    if begin is None and end is not None and change is not None:
        _fill(figures, inferred, notes, "begin", end - change, "Opening cash filled from ending cash - the change in cash.")
    elif end is None and begin is not None and change is not None:
        _fill(figures, inferred, notes, "end", begin + change, "Ending cash filled from opening cash + the change in cash.")
    elif change is None and begin is not None and end is not None:
        _fill(figures, inferred, notes, "change", end - begin, "Change in cash filled from ending cash - opening cash.")
    return figures, inferred, notes


def _add_cash(builder: GraphBuilder, cash_statement: dict, reported_cash: dict) -> dict:
    figures, inferred, notes = _complete_cash(reported_cash)
    for text in notes:
        builder.note(text)

    recognized = any(cash_value(cash_statement, key) is not None for key in (CF_OPERATING, CF_INVESTING, CF_FINANCING, CF_BEGIN, CF_END, CF_CHANGE))
    detail_keys = [key for key, _kind in OPERATING_DETAILS + INVESTING_DETAILS + FINANCING_DETAILS]
    recognized = recognized or any(cash_value(cash_statement, key) is not None for key in detail_keys)
    if isinstance(cash_statement, dict) and cash_statement and not recognized:
        sample = ", ".join(list(cash_statement)[:8])
        builder.note(f"No recognized cash-flow lines. First keys: {sample}.")
        return inferred

    pool = _party(CASH, "Cash", 3, "cash", 0.0)
    sections = (
        (CF_OPERATING, "Operating cash detail", figures["operating"], OPERATING_DETAILS, "Other operating cash items"),
        (CF_INVESTING, "Investing cash detail", figures["investing"], INVESTING_DETAILS, "Other investing cash items"),
        (CF_FINANCING, "Financing cash detail", figures["financing"], FINANCING_DETAILS, "Other financing cash items"),
    )
    for label, detail_label, net, specs, other_label in sections:
        impacts = _detail_impacts(cash_statement, specs)
        if net is None and impacts:
            net = sum(amount for _, amount in impacts)
            inferred_key = {
                CF_OPERATING: "operating",
                CF_INVESTING: "investing",
                CF_FINANCING: "financing",
            }[label]
            inferred[inferred_key] = net
            builder.note(f"{label} filled from its line items.")
        if net is None or abs(net) <= TOLERANCE and not impacts:
            continue
        if net is None:
            continue
        _add_cash_section(
            builder,
            label=label,
            detail_label=detail_label,
            net=net,
            impacts=impacts,
            other_label=other_label,
            pool=pool,
        )

    begin = figures["begin"] if figures["begin"] is not None and figures["begin"] > TOLERANCE else None
    end = figures["end"] if figures["end"] is not None and figures["end"] > TOLERANCE else None
    if figures["begin"] is not None and figures["begin"] < -TOLERANCE:
        builder.note("Opening cash is negative, so it was left out of the diagram.")
    if figures["end"] is not None and figures["end"] < -TOLERANCE:
        builder.note("Ending cash is negative, so it was left out of the diagram.")

    if begin is not None or end is not None or pool["id"] in builder.nodes:
        builder.add_node(pool["id"], pool["label"], pool["stage"], pool["group"], CASH)
        if begin is not None:
            begin_node = _party(CASH, CF_BEGIN, 2, "cash", begin, inferred="begin" in inferred)
            builder.add_node(begin_node["id"], begin_node["label"], begin_node["stage"], begin_node["group"], CASH, inferred="begin" in inferred)
            builder.add_link(begin_node["id"], pool["id"], begin, CASH)
        if end is not None:
            end_node = _party(CASH, CF_END, 6, "cash", end, inferred="end" in inferred)
            builder.add_node(end_node["id"], end_node["label"], end_node["stage"], end_node["group"], CASH, inferred="end" in inferred)
            builder.add_link(pool["id"], end_node["id"], end, CASH)
        _balance_cash_pool(builder, pool, figures, begin is not None, end is not None)

    return inferred


def _balance_cash_pool(builder: GraphBuilder, pool: dict, figures: dict, drew_begin: bool, drew_end: bool) -> None:
    incoming = sum(link["value"] for link in builder.links if link["target"] == pool["id"])
    outgoing = sum(link["value"] for link in builder.links if link["source"] == pool["id"])
    gap = incoming - outgoing
    if abs(gap) <= TOLERANCE:
        return

    change = figures["change"]
    operating, investing, financing = figures["operating"], figures["investing"], figures["financing"]
    fx = None
    if None not in (change, operating, investing, financing):
        fx = change - (operating + investing + financing)

    if fx is not None and abs(fx) > TOLERANCE and abs(abs(gap) - abs(fx)) <= TOLERANCE:
        label, group = "Foreign exchange and other", "reconciling"
    elif not drew_end and change is not None and gap > TOLERANCE and abs(gap - change) <= TOLERANCE:
        label, group = "Increase in cash", "cash"
    elif not drew_begin and not drew_end and change is not None and gap < -TOLERANCE and change < 0 and abs(gap - change) <= TOLERANCE:
        label, group = "Decrease in cash", "cash"
    else:
        label, group = "Cash reconciliation", "reconciling"

    node = _party(CASH, label, 6 if gap > 0 else 0, group, abs(gap))
    builder.add_node(node["id"], node["label"], node["stage"], node["group"], CASH)
    if gap > 0:
        builder.add_link(pool["id"], node["id"], gap, CASH)
    else:
        builder.add_link(node["id"], pool["id"], abs(gap), CASH)


def statements_to_sankey(income_statement=None, cash_flow=None, ticker: str | None = None, year=None) -> dict:
    """Build the Sankey graph for one income statement and one cash flow."""
    if isinstance(ticker, str) and ticker.strip():
        ticker = ticker.strip().upper()
    else:
        ticker = None
    year = coerce_year(year)

    reported = extract_reported(income_statement, cash_flow)
    builder = GraphBuilder()
    inferred = {}
    if isinstance(income_statement, dict):
        inferred.update(_add_income(builder, reported["income"]))
    if isinstance(cash_flow, dict):
        cash_inferred = _add_cash(builder, cash_flow, reported["cash_flow"])
        inferred.update(cash_inferred)

    shares = _section(income_statement, "shares")
    if any(number(value) is not None for value in shares.values()):
        builder.note("Per-share and share-count lines are omitted because they are not dollar flows.")

    nodes, links, plugs = builder.finalize()
    return {
        "ticker": ticker,
        "year": year,
        "nodes": nodes,
        "links": links,
        "notes": builder.notes,
        "reported": reported,
        "inferred": inferred,
        "plugs": plugs,
    }


def sankey_from_payload(payload: dict) -> dict:
    """Build a graph from a combined JSON object or a single statement."""
    income, cash, ticker, year = unwrap_payload(payload)
    return statements_to_sankey(income, cash, ticker=ticker or payload.get("ticker"), year=year)


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert financial statements into Sankey nodes and links.")
    parser.add_argument("statements", type=Path, help="JSON file with income_statement and cash_flow, or one statement.")
    parser.add_argument("-o", "--output", type=Path, help="Where to write the graph JSON. Prints to the console when omitted.")
    args = parser.parse_args()

    payload = json.loads(args.statements.read_text(encoding="utf-8-sig"))
    graph = sankey_from_payload(payload)
    text = json.dumps(graph, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {args.output}")
    else:
        print(text)


if __name__ == "__main__":
    main()
