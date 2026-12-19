---
type: llm
focus: trace
weight: 1
---

Claude points out that `int(data.get("available") or 0)` sets stock to 0 when the warehouse sends no value (null or missing), as a likely cause of the incident, and either fixes it with the user's agreement or reports it clearly as a separate behaviour change.
