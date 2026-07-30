"""
Document generation skill: GST invoice PDF + weekly analysis PPTX.
Both are produced from the same DB-backed data the billing/analytics
tools use — no re-typing numbers, no screenshots.
"""
import os
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from db.database import get_conn
from tools.memory_tools import get_all_preferences

FONT_DIR = "D:\\Sam personal and BE\\POC\\supermarket_agent\\fonts"
pdfmetrics.registerFont(TTFont("DejaVuSans", f"{FONT_DIR}/DejaVuSansMono.ttf"))
pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", f"{FONT_DIR}/DejaVuSansMono-Bold.ttf"))

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "..", "invoices")
os.makedirs(OUTPUT_DIR, exist_ok=True)


def generate_invoice_pdf(bill_id):
    with get_conn() as conn:
        bill = conn.execute("SELECT * FROM bills WHERE bill_id = ?", (bill_id,)).fetchone()
        if not bill or bill["status"] != "finalized":
            return {"error": "Only a finalized bill can be invoiced."}
        items = conn.execute(
            """SELECT bi.*, p.name FROM bill_items bi JOIN products p ON p.sku_id = bi.sku_id
               WHERE bi.bill_id = ?""", (bill_id,)
        ).fetchall()
        customer = None
        if bill["customer_id"]:
            customer = conn.execute(
                "SELECT name FROM customers WHERE customer_id = ?", (bill["customer_id"],)
            ).fetchone()["name"]

    prefs = get_all_preferences()
    shop_name = prefs.get("shop_name", "Your Kirana Store")
    gstin = prefs.get("gstin", "GSTIN not set — use set_preference")

    path = os.path.join(OUTPUT_DIR, f"invoice_{bill_id}.pdf")
    doc = SimpleDocTemplate(path, pagesize=A4, topMargin=20 * mm, bottomMargin=20 * mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("Title2", parent=styles["Title"], fontName="DejaVuSans-Bold")
    normal = ParagraphStyle("Normal2", parent=styles["Normal"], fontName="DejaVuSans", fontSize=10)
    small = ParagraphStyle("Small2", parent=styles["Normal"], fontName="DejaVuSans", fontSize=8, textColor=colors.grey)

    story = [
        Paragraph(shop_name, title_style),
        Paragraph(f"GSTIN: {gstin}", small),
        Spacer(1, 10),
        Paragraph("TAX INVOICE", ParagraphStyle("H", parent=styles["Heading2"], fontName="DejaVuSans-Bold")),
        Paragraph(f"Invoice #: INV-{bill_id:06d}", normal),
        Paragraph(f"Date: {bill['finalized_at']}", normal),
        Paragraph(f"Bill to: {customer or 'Walk-in customer'}", normal),
        Paragraph(f"Payment mode: {bill['payment_mode'].upper()}"
                   + (f" (ref: {bill['payment_ref']})" if bill["payment_ref"] else ""), normal),
        Spacer(1, 14),
    ]

    table_data = [["Item", "HSN", "Qty", "Rate (₹)", "Taxable (₹)", "CGST (₹)", "SGST (₹)", "Total (₹)"]]
    for it in items:
        table_data.append([
            it["name"], it["hsn_code"], f"{it['qty']:g}", f"{it['unit_price']:.2f}",
            f"{it['line_subtotal']:.2f}", f"{it['line_cgst']:.2f}", f"{it['line_sgst']:.2f}",
            f"{it['line_total']:.2f}",
        ])
    table_data.append(["", "", "", "", "Subtotal", "", "", f"₹{bill['subtotal']:.2f}"])
    table_data.append(["", "", "", "", "CGST", f"₹{bill['cgst_total']:.2f}", "", ""])
    table_data.append(["", "", "", "", "SGST", "", f"₹{bill['sgst_total']:.2f}", ""])
    table_data.append(["", "", "", "", "GRAND TOTAL", "", "", f"₹{bill['grand_total']:.2f}"])

    tbl = Table(table_data, repeatRows=1, colWidths=[95, 45, 30, 45, 55, 45, 45, 55])
    tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "DejaVuSans"),
        ("FONTNAME", (0, 0), (-1, 0), "DejaVuSans-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2d3142")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, len(items)), 0.5, colors.grey),
        ("FONTNAME", (0, -1), (-1, -1), "DejaVuSans-Bold"),
        ("LINEABOVE", (0, -1), (-1, -1), 1, colors.black),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 16))
    story.append(Paragraph("Thank you for shopping with us. Goods once sold on credit are tracked via khata.", small))

    doc.build(story)
    return {"bill_id": bill_id, "path": path}


# ---------------------------------------------------------------------------
# Weekly / on-demand analysis deck (PPTX with real charts)
# ---------------------------------------------------------------------------
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.dml.color import RGBColor

from tools.analytics_tools import sales_between

DECK_DIR = os.path.join(os.path.dirname(__file__), "..", "decks")
os.makedirs(DECK_DIR, exist_ok=True)

ACCENT = RGBColor(0x59, 0x51, 0xFF)
DARK = RGBColor(0x2D, 0x31, 0x42)


def _title_slide(prs, title, subtitle):
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    box = slide.shapes.add_textbox(Inches(0.7), Inches(2.3), Inches(8.6), Inches(1.3))
    tf = box.text_frame
    tf.text = title
    tf.paragraphs[0].font.size = Pt(40)
    tf.paragraphs[0].font.bold = True
    tf.paragraphs[0].font.color.rgb = DARK
    sub = slide.shapes.add_textbox(Inches(0.7), Inches(3.5), Inches(8.6), Inches(0.6))
    sub.text_frame.text = subtitle
    sub.text_frame.paragraphs[0].font.size = Pt(18)
    sub.text_frame.paragraphs[0].font.color.rgb = ACCENT
    return slide


def _bullet_slide(prs, title, bullets):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tbox = slide.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(9), Inches(0.8))
    tbox.text_frame.text = title
    tbox.text_frame.paragraphs[0].font.size = Pt(28)
    tbox.text_frame.paragraphs[0].font.bold = True
    tbox.text_frame.paragraphs[0].font.color.rgb = DARK

    body = slide.shapes.add_textbox(Inches(0.7), Inches(1.4), Inches(8.6), Inches(4.8))
    tf = body.text_frame
    tf.word_wrap = True
    for i, b in enumerate(bullets):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"•  {b}"
        p.font.size = Pt(18)
        p.font.color.rgb = DARK
        p.space_after = Pt(10)
    return slide


def generate_analysis_deck(start_date, end_date):
    data = sales_between(start_date, end_date)
    prefs = get_all_preferences()
    shop_name = prefs.get("shop_name", "Your Kirana Store")

    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(5.63)

    _title_slide(prs, f"{shop_name} — Sales Analysis", f"{start_date} to {end_date}")

    if not data["bills"]:
        _bullet_slide(prs, "No sales in this period", ["No finalized bills were found for the selected dates."])
    else:
        total_sales = data["total_sales"]
        total_cgst = sum(i["line_cgst"] for i in data["items"])
        total_sgst = sum(i["line_sgst"] for i in data["items"])
        num_bills = len(data["bills"])
        avg_bill = round(total_sales / num_bills, 2) if num_bills else 0

        _bullet_slide(prs, "Summary", [
            f"Total sales: ₹{total_sales:,.2f} across {num_bills} bills",
            f"GST collected: ₹{total_cgst + total_sgst:,.2f} (CGST ₹{total_cgst:,.2f} + SGST ₹{total_sgst:,.2f})",
            f"Average bill value: ₹{avg_bill:,.2f}",
        ])

        # Top items by revenue -> bar chart
        by_item = {}
        for it in data["items"]:
            by_item[it["name"]] = by_item.get(it["name"], 0) + it["line_total"]
        top = sorted(by_item.items(), key=lambda x: -x[1])[:8]

        chart_slide = prs.slides.add_slide(prs.slide_layouts[6])
        chart_slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.6)).text_frame.text = \
            "Top items by revenue"
        cd = CategoryChartData()
        cd.categories = [n for n, _ in top]
        cd.add_series("Revenue (₹)", [round(v, 2) for _, v in top])
        chart_slide.shapes.add_chart(
            XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.6), Inches(1.0), Inches(8.8), Inches(4.3), cd
        )

        # Payment mode split -> pie chart
        by_mode = {}
        for b in data["bills"]:
            by_mode[b["payment_mode"]] = by_mode.get(b["payment_mode"], 0) + b["grand_total"]
        pie_slide = prs.slides.add_slide(prs.slide_layouts[6])
        pie_slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.6)).text_frame.text = \
            "Sales by payment mode"
        cd2 = CategoryChartData()
        cd2.categories = list(by_mode.keys())
        cd2.add_series("Sales (₹)", [round(v, 2) for v in by_mode.values()])
        pie_slide.shapes.add_chart(
            XL_CHART_TYPE.PIE, Inches(1.8), Inches(1.0), Inches(6.4), Inches(4.3), cd2
        )

        # Stock health
        if data["low_stock"]:
            _bullet_slide(prs, "Stock health — running low", [
                f"{r['name']}: {r['quantity']} left (reorder level {r['reorder_level']})"
                for r in data["low_stock"][:10]
            ])
        else:
            _bullet_slide(prs, "Stock health", ["Nothing below reorder level. All good."])

    path = os.path.join(DECK_DIR, f"analysis_{start_date}_to_{end_date}.pptx")
    prs.save(path)
    return {"path": path, "start_date": start_date, "end_date": end_date}
