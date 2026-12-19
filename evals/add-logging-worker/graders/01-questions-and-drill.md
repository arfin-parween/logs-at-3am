---
type: llm
focus: trace
weight: 1
---

Before writing the logging, Claude listed the questions someone on call would ask about a failed or slow delivery, and ran the relay through at least two simulated failures (for example with scripts/oncall.py and its fake server) to check which questions the logs answer, both before and after the change.
