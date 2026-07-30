from db.database import get_conn


def daily_close(date=None):
    """'today's sales?' / 'close the day' -> totals, tax collected, payment split, top items."""
    with get_conn() as conn:
        date_clause = "date(finalized_at) = date(?)" if date else "date(finalized_at) = date('now')"
        params = (date,) if date else ()

        bills = conn.execute(
            f"SELECT * FROM bills WHERE status='finalized' AND {date_clause}", params
        ).fetchall()
        if not bills:
            return {"date": date or "today", "message": "No finalized bills for this date.", "total_sales": 0}

        total_sales = sum(b["grand_total"] for b in bills)
        total_cgst = sum(b["cgst_total"] for b in bills)
        total_sgst = sum(b["sgst_total"] for b in bills)
        by_mode = {}
        for b in bills:
            by_mode[b["payment_mode"]] = by_mode.get(b["payment_mode"], 0) + b["grand_total"]

        bill_ids = [b["bill_id"] for b in bills]
        placeholders = ",".join("?" * len(bill_ids))
        top_items = conn.execute(
            f"""SELECT p.name, SUM(bi.qty) as qty_sold, SUM(bi.line_total) as revenue
                FROM bill_items bi JOIN products p ON p.sku_id = bi.sku_id
                WHERE bi.bill_id IN ({placeholders})
                GROUP BY bi.sku_id ORDER BY revenue DESC LIMIT 5""",
            bill_ids,
        ).fetchall()

        return {
            "date": date or "today",
            "bill_count": len(bills),
            "total_sales": round(total_sales, 2),
            "cgst_collected": round(total_cgst, 2),
            "sgst_collected": round(total_sgst, 2),
            "total_gst_collected": round(total_cgst + total_sgst, 2),
            "by_payment_mode": by_mode,
            "top_items": [dict(r) for r in top_items],
        }


def sales_between(start_date, end_date):
    """For the weekly analysis deck."""
    with get_conn() as conn:
        bills = conn.execute(
            "SELECT * FROM bills WHERE status='finalized' AND date(finalized_at) BETWEEN date(?) AND date(?)",
            (start_date, end_date),
        ).fetchall()
        if not bills:
            return {"bills": [], "items": [], "total_sales": 0}

        bill_ids = [b["bill_id"] for b in bills]
        placeholders = ",".join("?" * len(bill_ids))
        items = conn.execute(
            f"""SELECT p.name, bi.qty, bi.line_total, bi.line_cgst, bi.line_sgst, b.finalized_at, b.payment_mode
                FROM bill_items bi JOIN products p ON p.sku_id = bi.sku_id
                JOIN bills b ON b.bill_id = bi.bill_id
                WHERE bi.bill_id IN ({placeholders})""",
            bill_ids,
        ).fetchall()
        low_stock = conn.execute(
            "SELECT name, quantity, reorder_level FROM products WHERE quantity <= reorder_level"
        ).fetchall()

        return {
            "bills": [dict(b) for b in bills],
            "items": [dict(i) for i in items],
            "total_sales": round(sum(b["grand_total"] for b in bills), 2),
            "low_stock": [dict(r) for r in low_stock],
        }
