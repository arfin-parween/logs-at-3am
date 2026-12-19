"""Create shop.db with a few products for trying sync_inventory.py."""
import sqlite3

db = sqlite3.connect("shop.db")
db.execute("DROP TABLE IF EXISTS products")
db.execute("CREATE TABLE products (sku TEXT PRIMARY KEY, name TEXT, stock INTEGER, active INTEGER)")
db.executemany("INSERT INTO products VALUES (?, ?, ?, ?)", [
    ("MUG-01", "Blue mug", 40, 1),
    ("MUG-02", "Red mug", 12, 1),
    ("TEE-S", "T-shirt S", 25, 1),
    ("TEE-M", "T-shirt M", 31, 1),
    ("TEE-L", "T-shirt L", 18, 1),
    ("CAP-01", "Cap", 7, 1),
    ("OLD-99", "Retired poster", 0, 0),
])
db.commit()
print("shop.db created")
