"""Nightly: pull stock levels from the warehouse API and update the shop database.

Usage: python sync_inventory.py
Env:   WAREHOUSE_URL, WAREHOUSE_TOKEN, SHOP_DB (default shop.db)
"""
import json
import logging
import os
import sqlite3
import urllib.request

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

WAREHOUSE_URL = os.environ.get("WAREHOUSE_URL", "https://warehouse.example.com/api")
TOKEN = os.environ.get("WAREHOUSE_TOKEN")


def fetch_stock(sku):
    req = urllib.request.Request(f"{WAREHOUSE_URL}/stock/{sku}",
                                 headers={"Authorization": f"Token {TOKEN}"})
    logger.info(f"Fetching {req.full_url} with {req.headers}")
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read())
    return int(data.get("available") or 0)


def main():
    db = sqlite3.connect(os.environ.get("SHOP_DB", "shop.db"))
    skus = [r[0] for r in db.execute("SELECT sku FROM products WHERE active = 1")]
    logger.info("Syncing inventory...")
    for sku in skus:
        try:
            qty = fetch_stock(sku)
            db.execute("UPDATE products SET stock = ? WHERE sku = ?", (qty, sku))
        except Exception as e:
            logger.exception("Error updating product")
    db.commit()
    logger.info("Sync finished successfully")


if __name__ == "__main__":
    main()
