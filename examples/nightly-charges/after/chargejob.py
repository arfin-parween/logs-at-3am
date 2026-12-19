"""Nightly job: charge every order in a CSV through the payment gateway.

Usage: python chargejob.py orders.csv
Env:   GATEWAY_URL, GATEWAY_KEY, RETRY_DELAY, LOG_LEVEL (default INFO)

Logs one JSON object per line on stderr. Every line carries run_id; every line about an
order carries order_id. Card tokens, emails and the gateway key are never logged.
"""
import csv
import json
import logging
import os
import socket
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone

GATEWAY_URL = os.environ.get("GATEWAY_URL", "https://api.payments.example.com")
GATEWAY_KEY = os.environ.get("GATEWAY_KEY")
GATEWAY_HOST = urllib.parse.urlsplit(GATEWAY_URL).hostname or "?"
if urllib.parse.urlsplit(GATEWAY_URL).port:
    GATEWAY_HOST += f":{urllib.parse.urlsplit(GATEWAY_URL).port}"
MAX_ATTEMPTS = 3
RETRY_DELAY = float(os.environ.get("RETRY_DELAY", "1"))  # seconds, grows per attempt
RUN_ID = uuid.uuid4().hex[:8]


class JsonLines(logging.Formatter):
    def format(self, record):
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
            "run_id": RUN_ID,
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exc"] = "".join(traceback.format_exception(*record.exc_info)).strip()
        return json.dumps(entry, default=str)


handler = logging.StreamHandler(sys.stderr)
handler.setFormatter(JsonLines())
log = logging.getLogger("chargejob")
log.addHandler(handler)
log.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
log.propagate = False


def emit(level, event, **fields):
    log.log(level, event, extra={"fields": fields})


class Declined(Exception):
    def __init__(self, status, reason):
        self.status, self.reason = status, reason


class GaveUp(Exception):
    def __init__(self, attempts, last_error, status=None):
        self.attempts, self.last_error, self.status = attempts, last_error, status


def gateway_error_code(err):
    try:
        return json.loads(err.read()).get("error", {}).get("code")
    except (ValueError, AttributeError, OSError):
        return None


def charge(order):
    """Returns (charge_id, attempts). Raises Declined or GaveUp."""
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
    status = last_error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            req = urllib.request.Request(f"{GATEWAY_URL}/charges", data=json.dumps(payload).encode(),
                                         headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read())["id"], attempt
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise Declined(e.code, gateway_error_code(e) or e.reason)
            status, last_error = e.code, f"HTTP {e.code}"
        except (urllib.error.URLError, socket.timeout) as e:
            status, last_error = None, str(getattr(e, "reason", e))
        backoff = RETRY_DELAY * attempt
        if attempt < MAX_ATTEMPTS:
            emit(logging.WARNING, "charge_retry", order_id=order["order_id"], attempt=attempt,
                 status=status, error=last_error, gateway=GATEWAY_HOST, retry_in_ms=int(backoff * 1000))
        time.sleep(backoff)
    raise GaveUp(MAX_ATTEMPTS, last_error, status)


def parse_amount(raw):
    if not raw.strip():
        raise ValueError("amount is empty")
    try:
        return round(float(raw) * 100)
    except ValueError:
        raise ValueError(f"amount {raw!r} is not a number")


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "orders.csv"
    started = time.monotonic()
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    emit(logging.INFO, "run_started", file=path, orders=len(rows), gateway=GATEWAY_HOST)

    counts = {"charged": 0, "declined": 0, "failed": 0, "skipped": 0}
    for line_no, row in enumerate(rows, start=2):  # line 1 is the header
        order_id = row.get("order_id") or f"line {line_no}"
        try:
            order = {"order_id": order_id, "amount_cents": parse_amount(row["amount"]),
                     "card_token": row["card_token"]}
        except ValueError as e:
            counts["skipped"] += 1
            emit(logging.WARNING, "order_skipped", order_id=order_id, file=path, line=line_no,
                 reason=str(e), charged=False)
            continue

        t0 = time.monotonic()
        try:
            charge_id, attempts = charge(order)
        except Declined as e:
            counts["declined"] += 1
            emit(logging.WARNING, "charge_declined", order_id=order_id, status=e.status, reason=e.reason,
                 charged=False, duration_ms=int((time.monotonic() - t0) * 1000))
        except GaveUp as e:
            counts["failed"] += 1
            emit(logging.ERROR, "charge_failed", order_id=order_id, attempts=e.attempts, status=e.status,
                 error=e.last_error, gateway=GATEWAY_HOST, charged=False,
                 duration_ms=int((time.monotonic() - t0) * 1000))
        except Exception:
            counts["failed"] += 1
            log.error("charge_crashed", exc_info=True,
                      extra={"fields": {"order_id": order_id, "charged": "unknown"}})
        else:
            counts["charged"] += 1
            emit(logging.INFO, "charge_ok", order_id=order_id, charge_id=charge_id,
                 amount_cents=order["amount_cents"], attempts=attempts,
                 duration_ms=int((time.monotonic() - t0) * 1000))

    level = logging.ERROR if counts["failed"] else logging.WARNING if (counts["declined"] or counts["skipped"]) else logging.INFO
    emit(level, "run_finished", orders=len(rows), **counts, duration_ms=int((time.monotonic() - started) * 1000))


if __name__ == "__main__":
    main()
