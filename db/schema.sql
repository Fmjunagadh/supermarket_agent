-- Supermarket Ops Agent — schema
-- SQLite, WAL mode. Business rules (oversell guard, khata, idempotency)
-- are enforced here / in db/database.py, never in the prompt.

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ---------- Owner preferences (memory that survives /new chat) ----------
CREATE TABLE IF NOT EXISTS preferences (
    key   TEXT PRIMARY KEY,      -- e.g. 'default_payment_mode', 'default_atta_sku', 'shop_name', 'gstin'
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Products ----------
CREATE TABLE IF NOT EXISTS products (
    sku_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,               -- 'Aashirvaad Atta 5kg'
    hsn_code     TEXT NOT NULL,
    gst_slab     REAL NOT NULL CHECK (gst_slab IN (0, 5, 12, 18, 28)),
    unit         TEXT NOT NULL CHECK (unit IN ('kg','g','l','ml','packet','dozen','piece')),
    is_loose     INTEGER NOT NULL DEFAULT 0,   -- 1 = sold by weight/volume (sugar, rice, dal)
    cost_price   REAL NOT NULL CHECK (cost_price >= 0),   -- per unit
    sell_price   REAL NOT NULL CHECK (sell_price >= 0),   -- MRP, per unit
    quantity     REAL NOT NULL DEFAULT 0 CHECK (quantity >= 0),  -- THE oversell guard: DB-level CHECK
    reorder_level REAL NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(name)
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sku_id      INTEGER NOT NULL REFERENCES products(sku_id),
    change_qty  REAL NOT NULL,        -- positive = stock-in, negative = sale/decrement
    reason      TEXT NOT NULL,        -- 'stock_in' | 'sale' | 'adjustment'
    ref_type    TEXT,                 -- 'bill' | 'manual'
    ref_id      INTEGER,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Customers / Khata (credit ledger) ----------
CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    phone       TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS khata_entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
    amount      REAL NOT NULL,         -- positive = debit (owed more), negative = payment/settle
    entry_type  TEXT NOT NULL CHECK (entry_type IN ('debit','payment')),
    ref_bill_id INTEGER,
    note        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Bills (multi-turn: draft -> finalized) ----------
CREATE TABLE IF NOT EXISTS bills (
    bill_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    status        TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','finalized','void')),
    payment_mode  TEXT CHECK (payment_mode IN ('cash','upi','card','credit')),
    payment_ref   TEXT,
    customer_id   INTEGER REFERENCES customers(customer_id),   -- set if khata sale
    subtotal      REAL,
    cgst_total    REAL,
    sgst_total    REAL,
    grand_total   REAL,
    idempotency_key TEXT UNIQUE,      -- Telegram update_id / client token -> prevents double-finalize
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    finalized_at  TEXT
);

CREATE TABLE IF NOT EXISTS bill_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    bill_id     INTEGER NOT NULL REFERENCES bills(bill_id) ON DELETE CASCADE,
    sku_id      INTEGER NOT NULL REFERENCES products(sku_id),
    qty         REAL NOT NULL CHECK (qty > 0),
    unit_price  REAL NOT NULL,         -- snapshot of sell_price at add-time
    gst_slab    REAL NOT NULL,         -- snapshot of gst_slab at add-time
    hsn_code    TEXT NOT NULL,
    line_subtotal REAL NOT NULL,
    line_cgst   REAL NOT NULL,
    line_sgst   REAL NOT NULL,
    line_total  REAL NOT NULL
);

-- ---------- Idempotency for inbound Telegram updates ----------
-- Telegram redelivers updates on timeout; every update_id is processed at most once.
CREATE TABLE IF NOT EXISTS processed_updates (
    update_id   INTEGER PRIMARY KEY,
    chat_id     INTEGER NOT NULL,
    result_summary TEXT,
    processed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Idempotency for tool-level actions (e.g. agent retries a tool call) ----------
CREATE TABLE IF NOT EXISTS tool_call_log (
    idempotency_key TEXT PRIMARY KEY,
    tool_name   TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------- Per-chat conversation state (so a process restart doesn't lose context) ----------
CREATE TABLE IF NOT EXISTS chat_sessions (
    chat_id     INTEGER PRIMARY KEY,
    messages_json TEXT NOT NULL DEFAULT '[]',
    open_bill_id  INTEGER,             -- the draft bill this chat is currently building, if any
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_stock_movements_sku ON stock_movements(sku_id);
CREATE INDEX IF NOT EXISTS idx_khata_customer ON khata_entries(customer_id);
CREATE INDEX IF NOT EXISTS idx_bill_items_bill ON bill_items(bill_id);
