"""
Billing skill. Key design decision: a bill is a DB row from the moment
the owner starts it ('make a bill: ...'), status='draft'. Every
add/remove/qty-change is a normal UPDATE against that draft row. Stock is
NOT touched until finalize_bill() — so an abandoned or edited bill never
corrupts inventory. finalize_bill() is the only place stock moves, and
it's wrapped in one SQLite transaction with the atomic oversell-guarded
decrement, so a bill either fully succeeds or fully rolls back.
"""
import json
from db.database import get_conn
from tools.gst import line_tax, bill_totals
from tools.inventory_tools import decrement_stock_atomic


def start_bill():
    with get_conn() as conn:
        cur = conn.execute("INSERT INTO bills (status) VALUES ('draft')")
        return {"bill_id": cur.lastrowid, "status": "draft"}


def add_item_to_bill(bill_id, sku_id, qty):
    with get_conn() as conn:
        bill = conn.execute("SELECT status FROM bills WHERE bill_id = ?", (bill_id,)).fetchone()
        if not bill:
            return {"error": f"No bill {bill_id}"}
        if bill["status"] != "draft":
            return {"error": f"Bill {bill_id} is {bill['status']}, cannot edit."}

        product = conn.execute("SELECT * FROM products WHERE sku_id = ?", (sku_id,)).fetchone()
        if not product:
            return {"error": f"No product with sku_id {sku_id}"}
        if qty > product["quantity"]:
            return {"error": f"Only {product['quantity']} {product['unit']} of '{product['name']}' in stock "
                              f"(asked for {qty}). Reduce quantity or drop the item."}
        if product["sell_price"] < product["cost_price"]:
            return {"error": f"'{product['name']}' is priced below cost — check pricing before selling."}

        existing = conn.execute(
            "SELECT id, qty FROM bill_items WHERE bill_id = ? AND sku_id = ?", (bill_id, sku_id)
        ).fetchone()
        new_qty = (existing["qty"] + qty) if existing else qty
        subtotal, cgst, sgst, total = line_tax(new_qty, product["sell_price"], product["gst_slab"])

        if existing:
            conn.execute(
                "UPDATE bill_items SET qty=?, line_subtotal=?, line_cgst=?, line_sgst=?, line_total=? WHERE id=?",
                (new_qty, subtotal, cgst, sgst, total, existing["id"]),
            )
        else:
            conn.execute(
                """INSERT INTO bill_items (bill_id, sku_id, qty, unit_price, gst_slab, hsn_code,
                                            line_subtotal, line_cgst, line_sgst, line_total)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (bill_id, sku_id, new_qty, product["sell_price"], product["gst_slab"], product["hsn_code"],
                 subtotal, cgst, sgst, total),
            )
        return {"bill_id": bill_id, "item": product["name"], "qty": new_qty, "line_total": total}


def remove_item_from_bill(bill_id, sku_id):
    with get_conn() as conn:
        bill = conn.execute("SELECT status FROM bills WHERE bill_id = ?", (bill_id,)).fetchone()
        if not bill or bill["status"] != "draft":
            return {"error": "Bill not found or not editable."}
        conn.execute("DELETE FROM bill_items WHERE bill_id = ? AND sku_id = ?", (bill_id, sku_id))
        return {"bill_id": bill_id, "removed_sku_id": sku_id}


def set_item_qty(bill_id, sku_id, new_qty):
    with get_conn() as conn:
        conn.execute("DELETE FROM bill_items WHERE bill_id = ? AND sku_id = ?", (bill_id, sku_id))
    if new_qty <= 0:
        return {"bill_id": bill_id, "sku_id": sku_id, "qty": 0, "status": "removed"}
    return add_item_to_bill(bill_id, sku_id, new_qty)


def view_bill(bill_id):
    with get_conn() as conn:
        bill = conn.execute("SELECT * FROM bills WHERE bill_id = ?", (bill_id,)).fetchone()
        if not bill:
            return {"error": f"No bill {bill_id}"}
        items = conn.execute(
            """SELECT bi.*, p.name FROM bill_items bi JOIN products p ON p.sku_id = bi.sku_id
               WHERE bi.bill_id = ?""", (bill_id,)
        ).fetchall()
        items = [dict(i) for i in items]
        subtotal, cgst, sgst, grand_total = bill_totals(items) if items else (0, 0, 0, 0)
        return {"bill_id": bill_id, "status": bill["status"], "items": items,
                "subtotal": subtotal, "cgst": cgst, "sgst": sgst, "grand_total": grand_total}


def finalize_bill(bill_id, payment_mode, payment_ref=None, customer_name=None, idempotency_key=None):
    """The only place stock actually moves. Wrapped in one transaction:
    every line's stock is decremented atomically (oversell guard) and if
    ANY line fails, the whole bill rolls back — no partial-billed stock.
    idempotency_key (pass the Telegram update_id / a client token) makes a
    retried 'finalize' a no-op that returns the original result instead of
    double-billing / double-decrementing.
    """
    with get_conn() as conn:
        if idempotency_key:
            prev = conn.execute(
                "SELECT bill_id FROM bills WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if prev:
                conn2 = conn  # already finalized bill, just re-read it
                return view_bill(prev["bill_id"])

        bill = conn.execute("SELECT * FROM bills WHERE bill_id = ?", (bill_id,)).fetchone()
        if not bill:
            return {"error": f"No bill {bill_id}"}
        if bill["status"] == "finalized":
            return view_bill(bill_id)  # already done — idempotent no-op
        if bill["status"] != "draft":
            return {"error": f"Bill {bill_id} is {bill['status']}, cannot finalize."}

        items = conn.execute("SELECT * FROM bill_items WHERE bill_id = ?", (bill_id,)).fetchall()
        if not items:
            return {"error": "Bill has no items."}

        if payment_mode == "credit" and not customer_name:
            return {"error": "Credit sale needs a customer name for khata."}

        customer_id = None
        if customer_name:
            row = conn.execute("SELECT customer_id FROM customers WHERE name = ?", (customer_name,)).fetchone()
            if row:
                customer_id = row["customer_id"]
            else:
                cur = conn.execute("INSERT INTO customers (name) VALUES (?)", (customer_name,))
                customer_id = cur.lastrowid

        # Atomic, oversell-guarded decrement for every line. If any line's
        # stock disappeared underneath us (a concurrent sale won the race),
        # we roll back the whole transaction and return a normal error —
        # never a raw exception — so no caller (bot, tests, a future API
        # route) can crash the process or double-bill by racing this call.
        try:
            for item in items:
                decrement_stock_atomic(conn, item["sku_id"], item["qty"])
        except ValueError as e:
            conn.rollback()
            return {"error": str(e)}

        items_d = [dict(i) for i in items]
        subtotal, cgst, sgst, grand_total = bill_totals(items_d)

        conn.execute(
            """UPDATE bills SET status='finalized', payment_mode=?, payment_ref=?, customer_id=?,
                                 subtotal=?, cgst_total=?, sgst_total=?, grand_total=?,
                                 idempotency_key=?, finalized_at=datetime('now')
               WHERE bill_id=?""",
            (payment_mode, payment_ref, customer_id, subtotal, cgst, sgst, grand_total,
             idempotency_key, bill_id),
        )

        if payment_mode == "credit":
            conn.execute(
                "INSERT INTO khata_entries (customer_id, amount, entry_type, ref_bill_id, note) VALUES (?,?,?,?,?)",
                (customer_id, grand_total, "debit", bill_id, "bill sale on credit"),
            )

        result = {"bill_id": bill_id, "status": "finalized", "subtotal": subtotal, "cgst": cgst,
                  "sgst": sgst, "grand_total": grand_total, "payment_mode": payment_mode}
        conn.commit()
        return result
