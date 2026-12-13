"""Invoice auditor: read a vendor bill, compare every line to the contract, flag overcharges.

Input: invoice text (or a PDF, converted with pdfplumber). Lines look like
    Item | Qty | Unit Price | Amount
If no lines are found and an LLM is configured, the LLM rewrites messy invoices into that format.
"""

import io
import json
import re
from collections import Counter

from app.core import config
from app.services import llm

_NUM = r"[-+]?\$?[\d,]*\.?\d+"


def _num(s: str) -> float:
    return float(s.replace("$", "").replace(",", "").strip())


def pdf_to_text(data: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def parse_invoice(text: str) -> dict:
    vendor = re.search(r"^[ \t]*Vendor[ \t]*:[ \t]*(.+)$", text, re.M | re.I)
    number = re.search(r"^[ \t]*Invoice[ \t]*(?:#|No\.?|Number)[ \t]*:?[ \t]*(.+)$", text, re.M | re.I)
    total = re.search(rf"^[ \t]*TOTAL\b[^\d$\n-]*({_NUM})[ \t]*$", text, re.M | re.I)
    lines = []
    for raw in text.splitlines():
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) != 4 or parts[0].upper() in ("ITEM", "TOTAL"):
            continue
        try:
            lines.append(
                {
                    "item": parts[0],
                    "qty": _num(parts[1]),
                    "unit_price": _num(parts[2]),
                    "amount": _num(parts[3]),
                }
            )
        except ValueError:
            continue
    return {
        "vendor": vendor.group(1).strip() if vendor else "",
        "invoice_number": number.group(1).strip() if number else "",
        "total": _num(total.group(1)) if total else None,
        "lines": lines,
    }


def _llm_normalize(text: str) -> str | None:
    return llm.generate(
        "Convert the invoice into plain text with these lines only: 'Vendor: <name>', "
        "'Invoice #: <number>', one line per charge as 'Item | Qty | Unit Price | Amount' "
        "(numbers only), and 'TOTAL | | | <amount>'. No other text.",
        text,
        max_tokens=1200,
    )


def load_contract(name: str = "cdn_contract.json") -> dict:
    return json.loads((config.tenant_dir() / "contracts" / name).read_text())


def audit(text: str, contract: dict | None = None) -> dict:
    contract = contract or load_contract()
    inv = parse_invoice(text)
    if not inv["lines"]:
        normalized = _llm_normalize(text)
        if normalized:
            inv = parse_invoice(normalized)
    if not inv["lines"]:
        return {
            "error": "No invoice lines found. Use 'Item | Qty | Unit Price | Amount' rows "
            "or set an LLM provider to read free-form invoices."
        }

    tol = contract.get("tolerance", 0.01)
    rates = contract.get("rates", {})
    usage = contract.get("usage_reported", {})
    flags = []

    def flag(kind, item, message, overcharge):
        flags.append(
            {"type": kind, "item": item, "message": message, "overcharge": round(max(overcharge, 0), 2)}
        )

    if contract.get("vendor") and inv["vendor"] and contract["vendor"].lower() != inv["vendor"].lower():
        flag(
            "vendor_mismatch",
            "-",
            f"Invoice vendor '{inv['vendor']}' does not match contract '{contract['vendor']}'.",
            0,
        )

    counts = Counter(ln["item"].lower() for ln in inv["lines"])
    seen = set()
    for ln in inv["lines"]:
        item, key = ln["item"], ln["item"].lower()

        if key in seen and counts[key] > 1:
            flag("duplicate", item, f"'{item}' is billed more than once.", ln["amount"])
            continue
        seen.add(key)

        if abs(ln["qty"] * ln["unit_price"] - ln["amount"]) > max(tol, 0.005 * ln["amount"]):
            flag(
                "math_error",
                item,
                f"{ln['qty']:,.0f} x ${ln['unit_price']} = ${ln['qty'] * ln['unit_price']:,.2f}, "
                f"but the invoice says ${ln['amount']:,.2f}.",
                ln["amount"] - ln["qty"] * ln["unit_price"],
            )

        contract_rate = next((v for k, v in rates.items() if k.lower() == key), None)
        if contract_rate is None:
            flag(
                "not_in_contract",
                item,
                f"'{item}' is not in the contract. Ask the vendor to remove it or justify it.",
                ln["amount"],
            )
            continue
        if ln["unit_price"] > contract_rate + 1e-9:
            flag(
                "rate_overcharge",
                item,
                f"Billed ${ln['unit_price']} per unit, contract rate is ${contract_rate}.",
                (ln["unit_price"] - contract_rate) * ln["qty"],
            )

        reported = next((v for k, v in usage.items() if k.lower() == key), None)
        if reported is not None and ln["qty"] > reported * (1 + tol):
            flag(
                "quantity_over_usage",
                item,
                f"Billed for {ln['qty']:,.0f} units, but our own usage logs show {reported:,.0f}.",
                (ln["qty"] - reported) * min(ln["unit_price"], contract_rate),
            )

    line_sum = round(sum(ln["amount"] for ln in inv["lines"]), 2)
    if inv["total"] is not None and abs(line_sum - inv["total"]) > tol:
        flag(
            "total_mismatch",
            "TOTAL",
            f"Lines add up to ${line_sum:,.2f}, but the invoice total is ${inv['total']:,.2f}.",
            inv["total"] - line_sum,
        )

    billed = inv["total"] if inv["total"] is not None else line_sum
    potential = round(sum(f["overcharge"] for f in flags), 2)
    return {
        "vendor": inv["vendor"],
        "invoice_number": inv["invoice_number"],
        "billed_total": billed,
        "line_count": len(inv["lines"]),
        "flags": flags,
        "potential_savings": potential,
        "expected_total": round(billed - potential, 2),
        "status": "review" if flags else "approved",
    }
