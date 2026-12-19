"""Nightly job: charge every order in a CSV through the payment gateway.

Usage: python chargejob.py orders.csv
Env:   GATEWAY_URL, GATEWAY_KEY, RETRY_DELAY
"""
import csv
import json
import logging
import os
import socket
import sys
import time
import urllib.error
import urllib.request

logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

GATEWAY_URL = os.environ.get("GATEWAY_URL", "https://api.payments.example.com")
GATEWAY_KEY = os.environ.get("GATEWAY_KEY")
MAX_ATTEMPTS = 3
RETRY_DELAY = float(os.environ.get("RETRY_DELAY", "1"))  # seconds, grows per attempt


def charge(order):
    payload = {
        "order_id": order["order_id"],
        "amount_cents": order["amount_cents"],
        "currency": "EUR",
        "card_token": order["card_token"],
    }
    headers = {
        "Authorization": f"Bearer {GATEWAY_KEY}",
        "Content-Type": "application/json",
        "Idempotency-Key": order["order_id"],
    }
    logger.debug(f"Sending request to {GATEWAY_URL}/charges with payload {payload} and headers {headers}")
    for attempt in range(MAX_ATTEMPTS):
        try:
            req = urllib.request.Request(f"{GATEWAY_URL}/charges", data=json.dumps(payload).encode(),
                                         headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = json.loads(resp.read())
                logger.debug(f"Response: {result}")
                return result
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise
            logger.error(f"Request failed: {e}. Retrying...")
        except (urllib.error.URLError, socket.timeout) as e:
            logger.error(f"Request failed: {e}. Retrying...")
        time.sleep(RETRY_DELAY * (attempt + 1))
    raise Exception("Max retries exceeded")


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "orders.csv"
    logger.info("Starting charge job")
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    logger.info(f"Loaded {len(rows)} orders")

    for row in rows:
        logger.debug(f"Processing row: {row}")
        try:
            order = {
                "order_id": row["order_id"],
                "amount_cents": round(float(row["amount"]) * 100),
                "card_token": row["card_token"],
            }
            logger.info(f"Charging customer {row['customer_email']}...")
            result = charge(order)
            logger.info(f"Successfully charged order {order['order_id']}")
        except Exception as e:
            logger.exception(f"Failed to process order {row['order_id']}: {e}")

    logger.info("Job completed successfully")


if __name__ == "__main__":
    main()
