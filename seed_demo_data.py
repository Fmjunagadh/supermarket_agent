"""Run once after init_db() to load a realistic starter catalogue."""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from db.database import init_db
from tools import inventory_tools as inv
from tools import memory_tools as mem

PRODUCTS = [
    # name, hsn, gst, unit, cost, sell, qty, reorder, is_loose
    ("Aashirvaad Atta 5kg", "1101", 5, "packet", 220, 260, 25, 5, False),
    ("Tata Salt 1kg", "2501", 5, "packet", 18, 24, 60, 10, False),
    ("Amul Butter 100g", "0405", 12, "packet", 50, 62, 30, 8, False),
    ("Fortune Sunflower Oil 1L", "1512", 5, "packet", 118, 145, 20, 5, False),
    ("Maggi 70g", "1902", 12, "packet", 10, 14, 40, 10, False),
    ("Parle-G", "1905", 18, "packet", 8, 10, 50, 10, False),
    ("Surf Excel 1kg", "3402", 18, "packet", 95, 120, 15, 5, False),
    ("Sugar (loose)", "1701", 0, "kg", 38, 45, 100, 20, True),
    ("Rice (loose)", "1006", 0, "kg", 42, 52, 150, 25, True),
    ("Toor Dal (loose)", "0713", 0, "kg", 110, 135, 60, 15, True),
]

if __name__ == "__main__":
    init_db()
    for name, hsn, gst, unit, cost, sell, qty, reorder, loose in PRODUCTS:
        print(inv.add_product(name, hsn, gst, unit, cost, sell, quantity=qty,
                               reorder_level=reorder, is_loose=loose))
    print(mem.set_preference("shop_name", "Junagadh General Store"))
    print(mem.set_preference("gstin", "27AAAAA0000A1Z5"))
    print("Seeded.")
