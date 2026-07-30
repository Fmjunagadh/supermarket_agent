"""
The tool surface. Each tool is intentionally thin (one job, one DB
concern) so the model composes them rather than us pre-baking workflows.
The model decides, e.g., that 'cut a bill' = start_bill + several
add_item_to_bill + finalize_bill; we don't hardcode that sequence anywhere.
"""
from tools import inventory_tools as inv
from tools import billing_tools as bl
from tools import khata_tools as kh
from tools import analytics_tools as an
from tools import document_tools as doc
from tools import memory_tools as mem

TOOLS = [
    # ---------- Inventory ----------
    {
        "name": "find_product",
        "description": "Search products by (partial) name. Use this FIRST whenever the owner names an item, "
                        "to resolve it to a sku_id and to check for ambiguity (e.g. 'atta' may match several "
                        "SKUs — if it does, ask the owner which one instead of guessing, unless a preference "
                        "like 'default_atta_sku' is set).",
        "input_schema": {
            "type": "object",
            "properties": {"name_query": {"type": "string"}},
            "required": ["name_query"],
        },
    },
    {
        "name": "add_product",
        "description": "Register a brand-new product/SKU that has never existed in the store before. "
                        "Do NOT use this to add stock of an existing product — use receive_stock for that.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "hsn_code": {"type": "string"},
                "gst_slab": {"type": "number", "enum": [0, 5, 12, 18, 28]},
                "unit": {"type": "string", "enum": ["kg", "g", "l", "ml", "packet", "dozen", "piece"]},
                "cost_price": {"type": "number"},
                "sell_price": {"type": "number"},
                "quantity": {"type": "number", "default": 0},
                "reorder_level": {"type": "number", "default": 0},
                "is_loose": {"type": "boolean", "default": False},
            },
            "required": ["name", "hsn_code", "gst_slab", "unit", "cost_price", "sell_price"],
        },
    },
    {
        "name": "receive_stock",
        "description": "Record stock coming in for an EXISTING product (a delivery/purchase). Optionally "
                        "update cost/sell price if the owner mentions new prices. Pass idempotency_key "
                        "(the inbound message id) so a redelivered message doesn't double-add stock.",
        "input_schema": {
            "type": "object",
            "properties": {
                "sku_id": {"type": "integer"},
                "qty": {"type": "number"},
                "new_cost_price": {"type": "number"},
                "new_sell_price": {"type": "number"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["sku_id", "qty"],
        },
    },
    {
        "name": "check_stock",
        "description": "Look up current quantity for a product by name, or list matches.",
        "input_schema": {
            "type": "object",
            "properties": {"name_query": {"type": "string"}},
            "required": ["name_query"],
        },
    },
    {
        "name": "low_stock_report",
        "description": "List every product at or below its reorder level. Use for 'what's running out?'.",
        "input_schema": {"type": "object", "properties": {}},
    },
    # ---------- Billing ----------
    {
        "name": "start_bill",
        "description": "Begin a new draft bill. Call this once when the owner starts cutting a bill; "
                        "subsequent items are added with add_item_to_bill. Nothing is charged to stock yet.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "add_item_to_bill",
        "description": "Add (or increase quantity of) one item on an open draft bill. Refuses if it would "
                        "oversell or sell below cost — surface that refusal to the owner, don't retry blindly.",
        "input_schema": {
            "type": "object",
            "properties": {
                "bill_id": {"type": "integer"},
                "sku_id": {"type": "integer"},
                "qty": {"type": "number"},
            },
            "required": ["bill_id", "sku_id", "qty"],
        },
    },
    {
        "name": "remove_item_from_bill",
        "description": "Drop an item entirely from a draft bill (e.g. 'drop the butter').",
        "input_schema": {
            "type": "object",
            "properties": {"bill_id": {"type": "integer"}, "sku_id": {"type": "integer"}},
            "required": ["bill_id", "sku_id"],
        },
    },
    {
        "name": "set_item_qty",
        "description": "Set an item's quantity on a draft bill to an exact number (e.g. 'make it 6 Maggi'). "
                        "Setting to 0 removes it.",
        "input_schema": {
            "type": "object",
            "properties": {
                "bill_id": {"type": "integer"}, "sku_id": {"type": "integer"}, "new_qty": {"type": "number"},
            },
            "required": ["bill_id", "sku_id", "new_qty"],
        },
    },
    {
        "name": "view_bill",
        "description": "Show current items and running total on a bill (draft or finalized).",
        "input_schema": {
            "type": "object", "properties": {"bill_id": {"type": "integer"}}, "required": ["bill_id"],
        },
    },
    {
        "name": "finalize_bill",
        "description": "Close out a draft bill: decrements stock atomically (oversell-guarded) and records "
                        "payment. This is the ONLY tool that moves stock for a sale. ALWAYS pass "
                        "idempotency_key (the inbound Telegram update_id) — if this exact update was already "
                        "processed, the same result is returned WITHOUT double-billing. If payment_mode is "
                        "'credit', customer_name is required (adds to khata).",
        "input_schema": {
            "type": "object",
            "properties": {
                "bill_id": {"type": "integer"},
                "payment_mode": {"type": "string", "enum": ["cash", "upi", "card", "credit"]},
                "payment_ref": {"type": "string"},
                "customer_name": {"type": "string"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["bill_id", "payment_mode", "idempotency_key"],
        },
    },
    # ---------- Khata ----------
    {
        "name": "add_to_khata",
        "description": "Add a manual credit debit for a customer not tied to a bill "
                        "(e.g. 'put ₹500 on Ramesh's credit').",
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_name": {"type": "string"}, "amount": {"type": "number"}, "note": {"type": "string"},
            },
            "required": ["customer_name", "amount"],
        },
    },
    {
        "name": "settle_khata",
        "description": "Record a payment against a customer's khata balance (e.g. 'Ramesh paid ₹300'). "
                        "Refuses if the customer has no khata record, or if the payment exceeds what's owed.",
        "input_schema": {
            "type": "object",
            "properties": {"customer_name": {"type": "string"}, "amount": {"type": "number"}},
            "required": ["customer_name", "amount"],
        },
    },
    {
        "name": "khata_balance",
        "description": "Get one customer's current khata balance.",
        "input_schema": {
            "type": "object", "properties": {"customer_name": {"type": "string"}}, "required": ["customer_name"],
        },
    },
    {
        "name": "all_khata_balances",
        "description": "List every customer with a non-zero khata balance.",
        "input_schema": {"type": "object", "properties": {}},
    },
    # ---------- Analytics ----------
    {
        "name": "daily_close",
        "description": "Summarize a day's finalized sales: total, GST collected, cash vs UPI vs card split, "
                        "top items. Defaults to today if no date given. Use for 'today's sales?' / 'close the day'.",
        "input_schema": {
            "type": "object", "properties": {"date": {"type": "string", "description": "YYYY-MM-DD, optional"}},
        },
    },
    # ---------- Documents ----------
    {
        "name": "generate_invoice_pdf",
        "description": "Generate a GST-correct tax invoice PDF for an already-finalized bill.",
        "input_schema": {
            "type": "object", "properties": {"bill_id": {"type": "integer"}}, "required": ["bill_id"],
        },
    },
    {
        "name": "generate_analysis_deck",
        "description": "Generate a PPTX sales-analysis deck (summary, top items chart, payment split chart, "
                        "stock health) for a date range. For 'this week's analysis' compute the last 7 days.",
        "input_schema": {
            "type": "object",
            "properties": {"start_date": {"type": "string"}, "end_date": {"type": "string"}},
            "required": ["start_date", "end_date"],
        },
    },
    # ---------- Memory / preferences ----------
    {
        "name": "set_preference",
        "description": "Save a standing owner preference that must persist across chats/sessions — e.g. "
                        "default_payment_mode, default_atta_sku (store the sku_id), shop_name, gstin. "
                        "Use whenever the owner says 'always ...' / 'default ... is ...' / gives shop details.",
        "input_schema": {
            "type": "object",
            "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
            "required": ["key", "value"],
        },
    },
]

DISPATCH = {
    "find_product": lambda **kw: inv.find_product(**kw),
    "add_product": lambda **kw: inv.add_product(**kw),
    "receive_stock": lambda **kw: inv.receive_stock(**kw),
    "check_stock": lambda **kw: inv.check_stock(**kw),
    "low_stock_report": lambda **kw: inv.low_stock_report(),
    "start_bill": lambda **kw: bl.start_bill(),
    "add_item_to_bill": lambda **kw: bl.add_item_to_bill(**kw),
    "remove_item_from_bill": lambda **kw: bl.remove_item_from_bill(**kw),
    "set_item_qty": lambda **kw: bl.set_item_qty(**kw),
    "view_bill": lambda **kw: bl.view_bill(**kw),
    "finalize_bill": lambda **kw: bl.finalize_bill(**kw),
    "add_to_khata": lambda **kw: kh.add_to_khata(**kw),
    "settle_khata": lambda **kw: kh.settle_khata(**kw),
    "khata_balance": lambda **kw: kh.khata_balance(**kw),
    "all_khata_balances": lambda **kw: kh.all_khata_balances(),
    "daily_close": lambda **kw: an.daily_close(**kw),
    "generate_invoice_pdf": lambda **kw: doc.generate_invoice_pdf(**kw),
    "generate_analysis_deck": lambda **kw: doc.generate_analysis_deck(**kw),
    "set_preference": lambda **kw: mem.set_preference(**kw),
}


def as_openai_tools():
    """Groq's API (like OpenAI's) wants {"type":"function","function":{name,description,parameters}}
    instead of Anthropic's flat {"name","description","input_schema"}. Converting here means the
    TOOLS list above stays the single source of truth for every tool's contract, regardless of
    which LLM provider's SDK is calling it."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        }
        for t in TOOLS
    ]


def run_tool(name, tool_input):
    if name not in DISPATCH:
        return {"error": f"Unknown tool '{name}'"}
    try:
        return DISPATCH[name](**tool_input)
    except TypeError as e:
        return {"error": f"Bad arguments for {name}: {e}"}
    except ValueError as e:
        # e.g. the oversell guard raising inside finalize_bill
        return {"error": str(e)}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}
