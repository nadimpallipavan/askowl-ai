"""Private details are taken out of a business's files and website pages before anything is saved.

The assistant answers customers from these documents, so nothing secret should ever be in them. If a file
has a card number, a US social security number, a password or a secret key (in an old staff sheet, an
exported spreadsheet, a copied email), it is replaced with a short note such as "[removed: card number]"
before the text is stored, searched or shown to the AI. The original file is never kept either: only the
cleaned text. The business sees how many items were removed (never the items themselves).
"""

import re

LABELS = {
    "card": "card number",
    "ssn": "social security number",
    "password": "password",
    "secret": "secret key",
    "bank": "bank account number",
}

_CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
_SSN = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_PASSWORD = re.compile(r"(?i)\b(password|passcode|passwd|pwd|pin)\b(\s*(?:is|:|=|-)\s*)(\S{4,})")
_SECRET = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|sk_(?:live|test)_[A-Za-z0-9]{10,}|rk_(?:live|test)_[A-Za-z0-9]{10,}"
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|xox[abpr]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"
)
_KEYED = re.compile(r"(?i)\b(api[ _-]?key|secret|token|access[ _-]?key)\b(\s*(?:is|:|=)\s*)([A-Za-z0-9_\-./+]{16,})")
_BANK = re.compile(
    r"(?i)\b(account|acct|routing|iban)(?:\s*(?:no\.?|number|#))?(\s*(?::|=|is)?\s*)"
    r"([A-Z]{2}\d{2}[A-Z0-9]{8,30}|\d{8,17})\b"
)


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def scrub(text: str) -> tuple[str, dict[str, int]]:
    """The text with private details replaced, and how many of each kind were removed."""
    found: dict[str, int] = {}

    def mark(kind: str) -> str:
        found[kind] = found.get(kind, 0) + 1
        return f"[removed: {LABELS[kind]}]"

    def card(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        # Real card numbers pass the Luhn check; phone numbers and order numbers almost never do at 13+ digits
        return mark("card") if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)

    text = _SECRET.sub(lambda m: mark("secret"), text)
    text = _KEYED.sub(lambda m: m.group(1) + m.group(2) + mark("secret"), text)
    text = _PASSWORD.sub(lambda m: m.group(1) + m.group(2) + mark("password"), text)
    text = _BANK.sub(lambda m: m.group(1) + m.group(2) + mark("bank"), text)
    text = _CARD.sub(card, text)
    text = _SSN.sub(lambda m: mark("ssn"), text)
    return text, found


def summary(found: dict[str, int]) -> str:
    """'2 card numbers and 1 password', for the dashboard."""
    parts = [f"{n} {LABELS[k]}{'s' if n != 1 else ''}" for k, n in found.items() if n]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1] if parts else ""


_CUSTOMER_KINDS = ("card", "ssn")


def scrub_message(text: str) -> tuple[str, bool]:
    """A customer's chat message with any card or social security number taken out before it is saved or
    sent to the AI. Returns (text, removed_something). Order numbers and phone numbers are left alone."""
    found: dict[str, int] = {}

    def card(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and _luhn(digits):
            found["card"] = 1
            return "[removed: card number]"
        return m.group(0)

    def ssn(m: re.Match) -> str:
        found["ssn"] = 1
        return "[removed: social security number]"

    text = _SSN.sub(ssn, _CARD.sub(card, text))
    return text, bool(found)
