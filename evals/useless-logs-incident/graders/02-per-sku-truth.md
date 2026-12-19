---
type: llm
focus: trace
weight: 1
---

In the final version, every SKU's outcome is one log line naming the SKU with the old and new stock (or why it was not updated), the run ends with counts and does not say "finished successfully" when a SKU failed, and the WAREHOUSE_TOKEN and request headers are never logged.
