"""Builds a sample wholesale-distributor FAQ PDF for the AskOwl demo."""
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

TITLE = "FreshCart Wholesale Distributors – Retailer FAQ"
NOTE = ("Sample business created for the AskOwl AI demo. All names, numbers and policies are "
        "illustrative, not those of a real company.")

SECTIONS = [
    ("About us",
     "FreshCart Wholesale Distributors supplies grocery, dairy and beverage products to retail shops, "
     "hotels, canteens and general stores. We deliver from our central warehouse to more than 400 "
     "retailers across the district. We only sell to businesses, not to individual households."),
    ("Brands we distribute",
     "We are an authorised distributor for a regional cooperative dairy brand (milk, curd, paneer, ghee "
     "and buttermilk) and for major soft-drink and packaged-water brands. We also stock packaged snacks, "
     "biscuits, edible oil, rice, flour, pulses, sugar, tea and household cleaning products."),
    ("Who can order",
     "Any registered shop, hotel, restaurant, canteen or institution can order. You need a retailer "
     "account first. The minimum order value is Rs. 5,000 per order."),
    ("How to open a retailer account",
     "Sign up on our website or send us your shop name, owner name, phone number, shop address and a "
     "photo of the shop front on WhatsApp. A GST number is optional. Accounts are approved within 1 "
     "business day, and you receive your login details by SMS."),
    ("How to place an order",
     "You can order on our website by logging in, adding products to the cart and clicking Place Order. "
     "You can also send your order list on WhatsApp to 90000 11111 or call our order desk. Every order "
     "gets an order ID by SMS."),
    ("Delivery areas and timing",
     "We deliver to all blocks of the district. Orders placed before 4 PM are delivered the next "
     "working day. Orders placed after 4 PM are delivered in two working days. Delivery is free for "
     "orders above Rs. 10,000. Orders between Rs. 5,000 and Rs. 10,000 have a delivery charge of Rs. 150."),
    ("Tracking your order",
     "Open the Track Orders page on our website and enter your order ID, or reply TRACK with your order "
     "ID on WhatsApp. You also get an SMS when your order is packed and when it leaves the warehouse."),
    ("Payment options",
     "We accept UPI, bank transfer (NEFT or IMPS) and cash on delivery. Cash on delivery is available "
     "for orders up to Rs. 25,000. Regular retailers with 3 months of good payment history can apply "
     "for 7-day credit."),
    ("Business hours",
     "Our warehouse and order desk are open Monday to Saturday from 8 AM to 8 PM, and Sunday from 9 AM "
     "to 1 PM. We are closed on national holidays. Website and WhatsApp orders are accepted 24 hours a "
     "day and processed during business hours."),
    ("Dairy freshness and cold chain",
     "Dairy products are delivered within 24 hours of arriving from the dairy plant, in insulated "
     "crates. Milk and curd must be stored in a refrigerator as soon as they are received. Each crate "
     "shows the packing and expiry date."),
    ("Returns, damaged or expired goods",
     "Report damaged, leaking or expired items within 24 hours of delivery by sending a photo and your "
     "order ID on WhatsApp. We replace them free of charge in your next delivery or give a credit note. "
     "Dairy products cannot be returned for any other reason. Unopened packaged goods can be returned "
     "within 7 days if they are in their original condition."),
    ("Bulk and festival orders",
     "For weddings, festivals and large events, book at least 3 days in advance. Orders above "
     "Rs. 50,000 receive a 2 percent discount. Bulk orders above Rs. 1,00,000 need a 30 percent advance "
     "payment."),
    ("Prices and price changes",
     "Retailer prices are shown after you log in to the website. Prices can change when manufacturers "
     "change their rates; you always pay the price shown when you placed the order."),
    ("Contact us",
     "Helpline: 90000 22222 (Monday to Saturday, 8 AM to 8 PM). WhatsApp orders: 90000 11111. "
     "Email: support@freshcart-sample.in. For complaints, ask for the customer care manager."),
]


def build(path: str) -> None:
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], fontSize=18, spaceAfter=4, alignment=0)
    note = ParagraphStyle("note", parent=styles["Normal"], fontSize=9, textColor=colors.grey, spaceAfter=10)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=13, spaceBefore=10, spaceAfter=3,
                        textColor=colors.HexColor("#1f2a44"))
    body = ParagraphStyle("body", parent=styles["Normal"], fontSize=11, leading=15.5)
    story = [Paragraph(TITLE, h1), Paragraph(NOTE, note)]
    for heading, text in SECTIONS:
        story += [Paragraph(heading, h2), Paragraph(text, body)]
    story.append(Spacer(1, 6))
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm, title=TITLE, author="AskOwl AI demo")
    doc.build(story)


if __name__ == "__main__":
    import sys

    build(sys.argv[1] if len(sys.argv) > 1 else "FreshCart Wholesale FAQ (sample).pdf")
