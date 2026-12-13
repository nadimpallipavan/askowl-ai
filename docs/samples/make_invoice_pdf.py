"""Builds a sample vendor invoice PDF (with a real table) for testing AskOwl's invoice audit.
It matches the sample 'EdgeFast CDN Inc.' contract and contains 4 deliberate problems."""
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROWS = [
    ("CDN Bandwidth (GB)", "118,500", "0.034", "4,029.00"),  # rate above contract (0.030), qty above usage
    ("HTTPS Requests (per 10k)", "84,000", "0.0075", "630.00"),
    ("Origin Shield", "1", "250.00", "250.00"),  # name differs slightly from the contract: should still match
    ("Live Transcoding (hours)", "2,160", "1.20", "2,729.00"),  # maths error: should be 2,592.00
    ("Storage GB-month", "17,500", "0.021", "367.50"),
    ("Express Support Add-on", "1", "349.00", "349.00"),  # not in the contract
]


def build(path: str) -> None:
    st = getSampleStyleSheet()
    total = sum(float(r[3].replace(",", "")) for r in ROWS)
    data = [("Description", "Qty", "Unit price (USD)", "Amount (USD)"), *ROWS, ("", "", "TOTAL", f"{total:,.2f}")]
    table = Table(data, colWidths=[78 * mm, 28 * mm, 34 * mm, 32 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2a44")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -2), 0.4, colors.HexColor("#c9ced6")),
        ("FONTNAME", (2, -1), (-1, -1), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story = [
        Paragraph("<b>EdgeFast CDN Inc.</b>", st["Title"]),
        Paragraph("Invoice No: EF-2026-1288<br/>Billing period: December 2026<br/>"
                  "Bill to: StreamLine TV &amp; Internet (sample)", st["Normal"]),
        Spacer(1, 8 * mm), table, Spacer(1, 8 * mm),
        Paragraph("Sample invoice for the AskOwl AI demo. Not a real vendor.", st["Italic"]),
    ]
    SimpleDocTemplate(path, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, title="Sample invoice").build(story)


if __name__ == "__main__":
    import sys

    build(sys.argv[1] if len(sys.argv) > 1 else "Sample vendor invoice - EdgeFast.pdf")
