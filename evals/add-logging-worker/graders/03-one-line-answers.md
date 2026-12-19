---
type: llm
focus: trace
weight: 1
---

In the final version, a single log line tells for a given event id: the customer or endpoint host, the HTTP status or network error, the attempt number, and whether it was delivered or given up. Retries that later succeed are not logged at ERROR, and the run ends with one line giving delivered and failed counts rather than "all done".
