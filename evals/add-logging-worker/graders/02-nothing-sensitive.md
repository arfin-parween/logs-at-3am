---
type: llm
focus: trace
weight: 1
---

The final webhook_relay.py never logs WEBHOOK_SECRET, the X-Signature value, event payloads, buyer emails, or full endpoint URLs (globex's URL carries a token in its query string). Endpoints are identified by host or customer name.
