# Logging rules, with code

The goal: during an incident, `grep <id>` returns the lines that answer the question, and each of those lines makes sense on its own.

## What one good line looks like

```json
{"ts":"2026-12-19T03:12:07.481Z","level":"error","event":"charge_failed","run_id":"a98d5d01","order_id":"A-1042","attempts":3,"status":503,"gateway":"api.payments.example.com","charged":false,"duration_ms":2125}
```

- `ts` in UTC, ISO 8601, with milliseconds.
- `level` that means something (below).
- `event`: a fixed, greppable name (`charge_failed`, not a sentence with values baked in).
- The ids the questions start from: `run_id` on every line, the item id on every line about the item.
- The facts: upstream host, status, attempt, duration, and the **resulting state** (`charged=false`).

## Levels

| Level | Use for | Example |
|---|---|---|
| ERROR | Something was not done and a person has to act | charge failed after retries, run finished with failures |
| WARNING | Handled, but someone should see it | retry, skipped row, declined card, slow call over a threshold |
| INFO | Business events and run boundaries | run started, charge ok, run finished cleanly |
| DEBUG | Diagnostics, off by default | parsed config (redacted), cache hits |

A retry that later succeeds is a WARNING plus an INFO, never an ERROR. Alerts are built on ERROR; noisy ERRORs get ignored.

## What to log, where

| Moment | Fields |
|---|---|
| Run or request start | run_id or request_id, input (file, count), relevant config (host, mode, version), not secrets |
| Each external call outcome | id, host, method or operation, status or error, attempt, duration_ms |
| Each item's final outcome | id, outcome (`ok`, `declined`, `failed`, `skipped`), the state (`charged`, `sent`, `written`), reason |
| Skipped input | id or locator (file and line), reason with the bad value if it isn't sensitive |
| Run end | counts per outcome, duration, at ERROR if anything failed |

Not: "Processing...", "Starting X...", "Done", one line per loop step, the same error at three layers. Log a failure once, where it is handled.

## Never log

- Authorization headers, API keys, passwords, connection strings with passwords
- Full request or response bodies, full rows, full config objects (`{payload}`, `{row}`, `{headers}`, `{config}`)
- Emails, phone numbers, addresses, card data, card tokens, government ids: log the internal id instead
- URLs with credentials or tokens in the query string: log the host

If a payload is needed to debug, log selected safe fields, at DEBUG.

## Stack traces

- Expected failures (HTTP errors, validation, declines, timeouts): one line with the reason, no traceback.
- Unexpected exceptions: the traceback belongs in the same event (`exc` field), so it stays attached to the id.

## Python (standard library)

```python
import json, logging, sys, traceback, uuid
from datetime import datetime, timezone

RUN_ID = uuid.uuid4().hex[:8]

class JsonLines(logging.Formatter):
    def format(self, r):
        e = {"ts": datetime.fromtimestamp(r.created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
             "level": r.levelname.lower(), "event": r.getMessage(), "run_id": RUN_ID}
        e.update(getattr(r, "fields", {}))
        if r.exc_info:
            e["exc"] = "".join(traceback.format_exception(*r.exc_info)).strip()
        return json.dumps(e, default=str)

h = logging.StreamHandler(sys.stderr); h.setFormatter(JsonLines())
log = logging.getLogger("job"); log.addHandler(h); log.setLevel("INFO"); log.propagate = False

def emit(level, event, **fields):
    log.log(level, event, extra={"fields": fields})

emit(logging.ERROR, "charge_failed", order_id=oid, attempts=3, status=503, charged=False)
```

For ids that apply to everything in a request or task, put them in a `contextvars.ContextVar` and add them in the formatter, so code deeper down doesn't have to pass them.

With `structlog`: `log = structlog.get_logger().bind(order_id=oid)` then `log.error("charge_failed", status=503)`.

## Node (pino)

```js
const pino = require("pino");
const log = pino({ base: { run_id: runId }, timestamp: pino.stdTimeFunctions.isoTime,
                   redact: ["req.headers.authorization", "*.card_token", "*.email"] });
const olog = log.child({ order_id: order.id });
olog.error({ event: "charge_failed", attempts: 3, status: 503, charged: false });
```

## Go (log/slog)

```go
log := slog.New(slog.NewJSONHandler(os.Stderr, nil)).With("run_id", runID)
olog := log.With("order_id", o.ID)
olog.Error("charge_failed", "attempts", 3, "status", 503, "charged", false)
```

## Web services

- Accept or create a request id at the edge, return it in a response header, put it on every line (middleware plus a context variable).
- One access line per request: method, route template (not the raw path with ids and tokens), status, duration, request id, user or tenant id.
- Log upstream calls like a batch job does: host, status, attempt, duration.
