"""
Proves the concurrency requirement, not just the sequential oversell guard:
fire N simultaneous sales of the same low-stock SKU from separate threads
(separate SQLite connections, like separate Telegram updates being handled
concurrently) and confirm stock never goes negative and the sum of
successful sales exactly matches what left the shelf.
"""
import sys, os, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from db.database import init_db, get_conn
from tools import inventory_tools as inv, billing_tools as bl

os.environ.setdefault("STORE_DB_PATH", "/tmp/concurrency_test.db")
import db.database as dbmod
dbmod.DB_PATH = "/tmp/concurrency_test.db"
if os.path.exists(dbmod.DB_PATH):
    os.remove(dbmod.DB_PATH)
init_db()

# Stock exactly 10 units. Fire 25 concurrent attempts to sell 1 unit each.
# Expected: exactly 10 succeed, 15 are refused, final stock = 0 (never negative).
sku = inv.add_product("Test Item", "0000", 5, "packet", 5, 8, quantity=10, reorder_level=0)["sku_id"]

results = {"success": 0, "refused": 0, "errors": []}
lock = threading.Lock()

def sell_one(i):
    try:
        b = bl.start_bill()
        add = bl.add_item_to_bill(b["bill_id"], sku, 1)
        if "error" in add:
            with lock:
                results["refused"] += 1
            return
        r = bl.finalize_bill(b["bill_id"], "cash", idempotency_key=f"concurrent-{i}")
        with lock:
            if r.get("status") == "finalized":
                results["success"] += 1
            else:
                results["refused"] += 1
    except ValueError:
        # This is the oversell guard doing its job (raised from the atomic
        # decrement when a concurrent thread already took the last unit) —
        # a real bot's tool_registry.run_tool catches this and returns it
        # to the model as a normal {"error": ...} tool result, not a crash.
        with lock:
            results["refused"] += 1
    except Exception as e:
        with lock:
            results["errors"].append(str(e))

threads = [threading.Thread(target=sell_one, args=(i,)) for i in range(25)]
for t in threads: t.start()
for t in threads: t.join()

final_stock = inv.check_stock(sku_id=sku)["quantity"]

print(f"Successful sales: {results['success']} (expected 10)")
print(f"Refused (oversell blocked): {results['refused']} (expected 15)")
print(f"Errors: {results['errors']}")
print(f"Final stock: {final_stock} (expected 0, must never be negative)")

assert results["success"] == 10, "Wrong number of successful sales — race condition!"
assert final_stock == 0, "Stock corrupted — went negative or didn't decrement correctly!"
assert not results["errors"], f"Unexpected errors: {results['errors']}"
print("\nPASS: concurrent sales did not oversell or corrupt stock.")
