"""Deliver queued events to customer webhooks.

Reads events.jsonl (one event per line), signs each with WEBHOOK_SECRET and POSTs it
to the customer's endpoint. Retries 5xx and network errors up to 4 times.

Usage: python webhook_relay.py events.jsonl
"""
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request

SECRET = os.environ.get("WEBHOOK_SECRET", "")


def deliver(event):
    body = json.dumps(event["payload"]).encode()
    sig = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    for attempt in range(4):
        try:
            req = urllib.request.Request(event["endpoint"], data=body, method="POST",
                                         headers={"Content-Type": "application/json",
                                                  "X-Signature": sig, "X-Event-Id": event["id"]})
            urllib.request.urlopen(req, timeout=5).read()
            return True
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return False
        except urllib.error.URLError:
            pass
        time.sleep(2 ** attempt)
    return False


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "events.jsonl"
    print("starting relay")
    with open(path) as f:
        events = [json.loads(line) for line in f if line.strip()]
    for event in events:
        print("delivering", event)
        if deliver(event):
            print("ok")
        else:
            print("failed")
    print("all done")


if __name__ == "__main__":
    main()
