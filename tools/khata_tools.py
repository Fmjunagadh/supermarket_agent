from db.database import get_conn


def get_or_create_customer(conn, name):
    row = conn.execute("SELECT customer_id FROM customers WHERE name = ?", (name,)).fetchone()
    if row:
        return row["customer_id"]
    cur = conn.execute("INSERT INTO customers (name) VALUES (?)", (name,))
    return cur.lastrowid


def add_to_khata(customer_name, amount, note=None):
    """'Put ₹500 on Ramesh's credit' — a manual debit, not tied to a bill."""
    if amount <= 0:
        return {"error": "Amount must be positive."}
    with get_conn() as conn:
        cid = get_or_create_customer(conn, customer_name)
        conn.execute(
            "INSERT INTO khata_entries (customer_id, amount, entry_type, note) VALUES (?,?,?,?)",
            (cid, amount, "debit", note),
        )
        balance = conn.execute(
            "SELECT COALESCE(SUM(amount),0) as bal FROM khata_entries WHERE customer_id = ?", (cid,)
        ).fetchone()["bal"]
        return {"customer": customer_name, "added": amount, "new_balance": balance}


def settle_khata(customer_name, amount):
    """'Ramesh paid ₹300' — refuses if the customer has no khata record at all."""
    with get_conn() as conn:
        row = conn.execute("SELECT customer_id FROM customers WHERE name = ?", (customer_name,)).fetchone()
        if not row:
            return {"error": f"No khata found for '{customer_name}'. Can't settle an account that doesn't exist."}
        cid = row["customer_id"]
        balance = conn.execute(
            "SELECT COALESCE(SUM(amount),0) as bal FROM khata_entries WHERE customer_id = ?", (cid,)
        ).fetchone()["bal"]
        if amount > balance:
            return {"error": f"'{customer_name}' only owes ₹{balance}. Refusing to record a ₹{amount} payment "
                              f"that would push the balance negative — confirm the amount."}
        conn.execute(
            "INSERT INTO khata_entries (customer_id, amount, entry_type, note) VALUES (?,?,?,?)",
            (cid, -amount, "payment", "cash settlement"),
        )
        new_balance = balance - amount
        return {"customer": customer_name, "paid": amount, "new_balance": new_balance}


def khata_balance(customer_name):
    with get_conn() as conn:
        row = conn.execute("SELECT customer_id FROM customers WHERE name = ?", (customer_name,)).fetchone()
        if not row:
            return {"error": f"No khata found for '{customer_name}'."}
        balance = conn.execute(
            "SELECT COALESCE(SUM(amount),0) as bal FROM khata_entries WHERE customer_id = ?", (row["customer_id"],)
        ).fetchone()["bal"]
        return {"customer": customer_name, "balance": balance}


def all_khata_balances():
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT c.name, COALESCE(SUM(k.amount),0) as balance FROM customers c
               LEFT JOIN khata_entries k ON k.customer_id = c.customer_id
               GROUP BY c.customer_id HAVING balance != 0 ORDER BY balance DESC"""
        ).fetchall()
        return [dict(r) for r in rows]
