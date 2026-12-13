"""Invoice auditor: read a vendor bill, compare every line with that vendor's contract, flag problems.

Reads three common layouts (PDF or text):
    Item | Qty | Unit Price | Amount          (pipe-separated)
    CDN Bandwidth (GB)   120,000   0.040   4,800.00   (columns separated by spaces / PDF text)
    PDF tables                                  (pdfplumber table extraction)
If nothing is found and an LLM key is configured, the LLM rewrites the invoice into the pipe layout.

Checks: rate above contract, quantity above our own measured usage, duplicate lines, maths errors,
items not in the contract, and a total that doesn't add up.
"""

import difflib
import io
import json
import re
from collections import Counter

from app.core import config
from app.services import llm

_NUM = r"[-+]?\$?(?:Rs\.?|₹|INR)?\s?[\d,]*\.?\d+"
_HEADER_WORDS = {
    "item",
    "description",
    "qty",
    "quantity",
    "unit",
    "price",
    "rate",
    "amount",
    "total",
    "subtotal",
}
# Item text, then quantity, unit price and amount at the end of the line (spaces or tabs between)
_COLUMNS = re.compile(
    r"^\s*(?P<item>[A-Za-z][^\t]*?)\s{2,}(?P<qty>[\d,]+(?:\.\d+)?)\s+(?P<price>"
    + _NUM
    + r")\s+(?P<amount>"
    + _NUM
    + r")\s*$"
)
_COLUMNS_LOOSE = re.compile(
    r"^\s*(?P<item>[A-Za-z].*?)\s+(?P<qty>[\d,]+(?:\.\d+)?)\s+(?P<price>"
    + _NUM
    + r")\s+(?P<amount>"
    + _NUM
    + r")\s*$"
)


def _num(s: str) -> float:
    s = re.sub(r"(Rs\.?|₹|INR|\$)", "", s, flags=re.I)
    return float(s.replace(",", "").strip())


def pdf_to_text(data: bytes) -> str:
    """PDF text, with any tables appended as pipe rows so they parse reliably."""
    import pdfplumber

    parts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
            for table in page.extract_tables() or []:
                for row in table:
                    cells = [(c or "").replace("\n", " ").strip() for c in row]
                    cells = [c for c in cells if c]
                    if len(cells) >= 4:
                        parts.append(" | ".join([" ".join(cells[:-3]), *cells[-3:]]))
    return "\n".join(parts)


def _is_header_or_total(item: str) -> bool:
    words = set(re.findall(r"[a-z]+", item.lower()))
    return (
        bool(words)
        and words <= _HEADER_WORDS
        or item.strip().lower().startswith(("total", "subtotal", "tax", "gst"))
    )


def _line(item: str, qty: str, price: str, amount: str) -> dict | None:
    item = item.strip(" .:-")
    if not item or _is_header_or_total(item):
        return None
    try:
        return {"item": item, "qty": _num(qty), "unit_price": _num(price), "amount": _num(amount)}
    except ValueError:
        return None


def parse_invoice(text: str) -> dict:
    vendor = re.search(r"^[ \t]*(?:Vendor|From|Supplier|Seller)[ \t]*:[ \t]*(.+)$", text, re.M | re.I)
    number = re.search(r"^[ \t]*Invoice[ \t]*(?:#|No\.?|Number)[ \t]*:?[ \t]*(\S.*)$", text, re.M | re.I)
    total = re.search(rf"^[ \t]*(?:Grand[ \t]+)?TOTAL\b[^\d$₹\n-]*({_NUM})[ \t]*$", text, re.M | re.I)

    # Table/pipe rows are the most reliable; PDFs also repeat them as plain text lines, so text
    # columns are only used when the invoice has no table rows at all.
    pipe_rows, column_rows = [], []
    for raw in text.splitlines():
        if raw.count("|") == 3:
            row = _line(*[p.strip() for p in raw.split("|")])
            if row:
                pipe_rows.append(row)
        else:
            m = _COLUMNS.match(raw) or _COLUMNS_LOOSE.match(raw)
            row = _line(m["item"], m["qty"], m["price"], m["amount"]) if m else None
            if row:
                column_rows.append(row)
    lines = pipe_rows or column_rows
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
        max_tokens=1500,
    )


def _norm(name: str) -> str:
    """'Origin Shield (monthly)' -> 'origin shield': drop notes in brackets and punctuation."""
    name = re.sub(r"\([^)]*\)", " ", name.lower())
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def _match(name: str, options: dict) -> tuple[str | None, float | None]:
    """Find the contract item for an invoice line: exact, same words ignoring bracket notes,
    then a close spelling (typos, plurals)."""
    lowered = {k.lower(): k for k in options}
    if name.lower() in lowered:
        k = lowered[name.lower()]
        return k, options[k]
    flat = {re.sub(r"[^a-z0-9]+", " ", k.lower()).strip(): k for k in options}
    flat_name = re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()
    if flat_name in flat:  # same words, different punctuation: 'Storage GB-month' vs 'Storage (GB-month)'
        return flat[flat_name], options[flat[flat_name]]
    normed = {_norm(k): k for k in options}
    if _norm(name) in normed:
        k = normed[_norm(name)]
        return k, options[k]
    close = difflib.get_close_matches(_norm(name), list(normed), n=1, cutoff=0.85)
    if close:
        k = normed[close[0]]
        return k, options[k]
    return None, None


def pick_contract(text: str, vendor: str, contracts: list[dict]) -> dict | None:
    """Choose the contract whose vendor appears on the invoice."""
    hay = f"{vendor}\n{text[:3000]}".lower()
    for c in sorted(contracts, key=lambda c: -len(c["vendor"])):
        if c["vendor"].lower() in hay:
            return c
    if vendor:
        names = {c["vendor"].lower(): c for c in contracts}
        close = difflib.get_close_matches(vendor.lower(), list(names), n=1, cutoff=0.8)
        if close:
            return names[close[0]]
    return None


def audit(text: str, contract: dict) -> dict:
    inv = parse_invoice(text)
    if not inv["lines"]:
        normalized = _llm_normalize(text)
        if normalized:
            inv = parse_invoice(normalized)
    if not inv["lines"]:
        return {
            "error": "No invoice lines found. Each charge needs an item name, quantity, unit price and "
            "amount. Add an AI key in settings to read free-form invoices."
        }

    tol = float(contract.get("tolerance", 0.01))
    rates = contract.get("rates", {})
    usage = contract.get("usage_reported", {})
    flags = []

    def flag(kind, item, message, overcharge):
        flags.append(
            {"type": kind, "item": item, "message": message, "overcharge": round(max(overcharge, 0), 2)}
        )

    if contract.get("vendor") and inv["vendor"]:
        if difflib.SequenceMatcher(None, contract["vendor"].lower(), inv["vendor"].lower()).ratio() < 0.8:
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

        expected = ln["qty"] * ln["unit_price"]
        if abs(expected - ln["amount"]) > max(tol, 0.005 * ln["amount"]):
            flag(
                "math_error",
                item,
                f"{ln['qty']:,.0f} x {ln['unit_price']:,} = {expected:,.2f}, "
                f"but the invoice says {ln['amount']:,.2f}.",
                ln["amount"] - expected,
            )

        contract_item, contract_rate = _match(item, rates)
        if contract_rate is None:
            flag(
                "not_in_contract",
                item,
                f"'{item}' is not in the contract. Ask the vendor to remove or justify it.",
                ln["amount"],
            )
            continue
        if ln["unit_price"] > contract_rate + 1e-9:
            flag(
                "rate_overcharge",
                item,
                f"Billed {ln['unit_price']:,} per unit, contract rate is {contract_rate:,}.",
                (ln["unit_price"] - contract_rate) * ln["qty"],
            )
        _, reported = _match(contract_item, usage)
        if reported is not None and ln["qty"] > reported * (1 + tol):
            flag(
                "quantity_over_usage",
                item,
                f"Billed for {ln['qty']:,.0f} units, but your own usage records show {reported:,.0f}.",
                (ln["qty"] - reported) * min(ln["unit_price"], contract_rate),
            )

    line_sum = round(sum(ln["amount"] for ln in inv["lines"]), 2)
    if inv["total"] is not None and abs(line_sum - inv["total"]) > max(tol, 0.01):
        flag(
            "total_mismatch",
            "TOTAL",
            f"Lines add up to {line_sum:,.2f}, but the invoice total is {inv['total']:,.2f}.",
            inv["total"] - line_sum,
        )

    billed = inv["total"] if inv["total"] is not None else line_sum
    potential = round(sum(f["overcharge"] for f in flags), 2)
    return {
        "vendor": inv["vendor"] or contract.get("vendor", ""),
        "invoice_number": inv["invoice_number"],
        "billed_total": billed,
        "line_count": len(inv["lines"]),
        "lines": inv["lines"],
        "flags": flags,
        "potential_savings": potential,
        "expected_total": round(billed - potential, 2),
        "status": "review" if flags else "approved",
    }


def load_sample_contract() -> dict:
    return json.loads((config.TENANTS_DIR / "demo_streaming" / "contracts" / "cdn_contract.json").read_text())
