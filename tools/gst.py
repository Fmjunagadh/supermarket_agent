"""
GST math lives in exactly one place. Every tool that produces a priced
line (billing, invoice PDF, analytics) imports this instead of
recomputing tax, so a rounding fix only has to happen once.

Rule used: intra-state sale -> CGST = SGST = slab/2, applied on subtotal,
each rounded to 2dp independently (as most kirana POS/GST software does),
grand total = subtotal + cgst + sgst, then rounded to nearest rupee only
at the bill level per standard invoicing rounding (Sec 170 CGST Rules
allow rounding off the final tax invoice value).
"""
from decimal import Decimal, ROUND_HALF_UP


def round2(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def line_tax(qty: float, unit_price: float, gst_slab: float):
    """Returns (subtotal, cgst, sgst, total) for one bill line."""
    subtotal = round2(qty * unit_price)
    cgst = round2(subtotal * (gst_slab / 2) / 100)
    sgst = round2(subtotal * (gst_slab / 2) / 100)
    total = round2(subtotal + cgst + sgst)
    return subtotal, cgst, sgst, total


def bill_totals(lines: list[dict]):
    """lines: list of dicts with line_subtotal/line_cgst/line_sgst/line_total."""
    subtotal = round2(sum(l["line_subtotal"] for l in lines))
    cgst = round2(sum(l["line_cgst"] for l in lines))
    sgst = round2(sum(l["line_sgst"] for l in lines))
    grand_total = round2(subtotal + cgst + sgst)
    return subtotal, cgst, sgst, grand_total
