"""
Inventory skill. Grounding rule: nothing here ever invents a price or a
product — every read goes to SQLite, every write is atomic SQL.
"""
from db.database import get_conn


def add_product(name, hsn_code, gst_slab, unit, cost_price, sell_price,
                 quantity=0, reorder_level=0, is_loose=False):
    with get_conn() as conn:
        existing = conn.execute("SELECT sku_id FROM products WHERE name = ?", (name,)).fetchone()
        if existing:
            return {"error": f"Product '{name}' already exists (sku_id={existing['sku_id']}). "
                              f"Use receive_stock to add quantity, not add_product."}
        cur = conn.execute(
            """INSERT INTO products (name, hsn_code, gst_slab, unit, is_loose, cost_price,
                                      sell_price, quantity, reorder_level)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (name, hsn_code, gst_slab, unit, int(is_loose), cost_price, sell_price, quantity, reorder_level),
        )
        return {"sku_id": cur.lastrowid, "name": name, "status": "created"}


def find_product(name_query):
    """Fuzzy-ish lookup so the agent can resolve 'atta' -> candidates and ask, rather than guess."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT sku_id, name, unit, sell_price, quantity, gst_slab FROM products "
            "WHERE name LIKE ? ORDER BY name", (f"%{name_query}%",)
        ).fetchall()
        return [dict(r) for r in rows]


def get_product(sku_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM products WHERE sku_id = ?", (sku_id,)).fetchone()
        return dict(row) if row else None


def receive_stock(sku_id, qty, new_cost_price=None, new_sell_price=None, idempotency_key=None):
    """Stock-in. Idempotent via idempotency_key so a retried 'stock arrived' message
    (e.g. Telegram redelivery) doesn't double-add quantity."""
    with get_conn() as conn:
        if idempotency_key:
            prev = conn.execute(
                "SELECT result_json FROM tool_call_log WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            if prev:
                import json
                return json.loads(prev["result_json"])

        product = conn.execute("SELECT * FROM products WHERE sku_id = ?", (sku_id,)).fetchone()
        if not product:
            return {"error": f"No product with sku_id {sku_id}"}

        updates, params = ["quantity = quantity + ?"], [qty]
        if new_cost_price is not None:
            updates.append("cost_price = ?"); params.append(new_cost_price)
        if new_sell_price is not None:
            updates.append("sell_price = ?"); params.append(new_sell_price)
        params.append(sku_id)
        conn.execute(f"UPDATE products SET {', '.join(updates)} WHERE sku_id = ?", params)
        conn.execute(
            "INSERT INTO stock_movements (sku_id, change_qty, reason, ref_type) VALUES (?,?,?,?)",
            (sku_id, qty, "stock_in", "manual"),
        )
        new_qty = conn.execute("SELECT quantity FROM products WHERE sku_id = ?", (sku_id,)).fetchone()["quantity"]
        result = {"sku_id": sku_id, "name": product["name"], "added": qty, "new_quantity": new_qty}

        if idempotency_key:
            import json
            conn.execute(
                "INSERT INTO tool_call_log (idempotency_key, tool_name, result_json) VALUES (?,?,?)",
                (idempotency_key, "receive_stock", json.dumps(result)),
            )
        return result


def decrement_stock_atomic(conn, sku_id, qty):
    """THE oversell guard. Single conditional UPDATE: only succeeds if enough stock
    exists, checked and decremented in the same atomic statement so two concurrent
    sales can't both pass a 'check then write' race. Caller must be inside a
    transaction (i.e. called with the same `conn` used by the finalize-bill flow)."""
    cur = conn.execute(
        "UPDATE products SET quantity = quantity - ? WHERE sku_id = ? AND quantity >= ?",
        (qty, sku_id, qty),
    )
    if cur.rowcount == 0:
        current = conn.execute("SELECT quantity, name FROM products WHERE sku_id = ?", (sku_id,)).fetchone()
        avail = current["quantity"] if current else 0
        name = current["name"] if current else f"sku {sku_id}"
        raise ValueError(f"Oversell blocked: '{name}' has only {avail} in stock, tried to sell {qty}.")
    conn.execute(
        "INSERT INTO stock_movements (sku_id, change_qty, reason, ref_type) VALUES (?,?,?,?)",
        (sku_id, -qty, "sale", "bill"),
    )


def check_stock(name_query=None, sku_id=None):
    with get_conn() as conn:
        if sku_id:
            row = conn.execute("SELECT * FROM products WHERE sku_id = ?", (sku_id,)).fetchone()
            return dict(row) if row else {"error": "not found"}
        rows = conn.execute(
            "SELECT sku_id, name, unit, quantity, reorder_level FROM products WHERE name LIKE ?",
            (f"%{name_query}%",),
        ).fetchall()
        return [dict(r) for r in rows]


def low_stock_report():
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT sku_id, name, unit, quantity, reorder_level FROM products "
            "WHERE quantity <= reorder_level ORDER BY (quantity - reorder_level) ASC"
        ).fetchall()
        return [dict(r) for r in rows]
