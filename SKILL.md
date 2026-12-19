---
name: logs-at-3am
description: Make logs answer the questions someone asks during an incident (which order or request failed, what the upstream said, how many attempts, was the customer charged, when, how did the run end) by writing those questions first, running the program through simulated incidents with a fake upstream, and checking that one grep-able log line answers each, with no secrets, emails or card tokens logged, no stack traces for expected failures, and no "completed successfully" after failures. Use when adding or reviewing logging in a job, worker, cron script, CLI, integration or service, when the user says the logs were useless during an incident, "we couldn't tell what happened", logs are too noisy, or asks to add logging, observability or structured logs.
---

# Logs at 3am

Logging gets written while the code works, by someone who knows what it does. It gets read at 3am, during an incident, by someone who doesn't, with one question: *what happened to this order?*

Typical AI-written logging fails that reader: `ERROR: Request failed: HTTP Error 503. Retrying...` with no order id, `Failed to process order A-1042: Max retries exceeded` followed by a 15-line traceback, the full request with the API key and card token at DEBUG, no timestamps, 700 lines for 40 orders, and `Job completed successfully` at the end of a run where nothing was charged.

This skill **starts from the questions**: write down what on-call will ask, break the program in the ways it really breaks, and check that the logs answer each question in **one line** that grep finds.

## The workflow

### 1. Write the 3am questions first

Before touching any logging, list what someone will ask when this program misbehaves. Name real ids from the test data.

| Program | Questions |
|---|---|
| Batch job / cron | Which item failed? What did the upstream say? How many attempts? Was it done or not (charged, sent, written)? When? Which input line was skipped and why? How did the run end (counts)? |
| Worker / consumer | Which message? How many times delivered? Where did it go after failing (retry, dead letter)? How long did it wait in the queue? |
| Web service | Which request (request id)? Which user or tenant? Which upstream call was slow, and how slow? What status went back to the client? |
| Any external call | Which host? Status code or error? Duration? Attempt number? Outcome known or unknown (a timeout after sending)? |

Add the support questions too: *"the customer says they were charged twice: what's the charge id?"*

### 2. Write the drill

Write `oncall.json` (format at the top of `scripts/oncall.py`, full example in `examples/nightly-charges/oncall.json`):

- **runs**: one per incident type. A mixed night (one item fails, one is slow, one recovers on retry, one is rejected, one input row is bad) and a full outage (everything fails) cover most programs.
- **gateway**: how the drill's fake upstream answers, matched on the request body: `{"match": "A-1042", "status": 503}`, `"statuses": [502, 200]` for a retry that recovers, `"delay": 2.5` for slow, `"body"` for an error payload. Point the program at it with `{server}` in `env`.
- **questions**: each becomes regexes that must all match **one line**: the id plus the answer (`["A-1042", "\\b503\\b"]`). One line, because that is what grep returns, and because lines from parallel workers interleave.
- **misleading**: lines that must not exist, like `completed successfully` after failures.
- **never_log**: patterns for data that must not appear (tokens, emails, card data). Values of env vars named `*KEY*`, `*TOKEN*`, `*SECRET*`, `*PASSWORD*` are checked automatically.

### 3. Run it on the current code

```bash
python3 <skill-dir>/scripts/oncall.py oncall.json
```

Each run uses a fresh temporary copy of the work folder. The report shows each question as `ok` or `MISS`, every misleading line, the number of log lines, stack traces, and every leak with its count. Show this to the user before changing anything: it is the case for the change.

### 4. Fix the logging

Rules, in order of impact (`references/logging-rules.md` has code for Python, Node and Go):

1. **One event per line, with the ids on it.** `order_id`, `request_id`, `run_id`, `user_id`: whatever the questions start from goes on every line about that thing. Bind ids once (a context, adapter or child logger), don't retype them.
2. **Log outcomes at the boundaries, not steps in between.** Run started (input, counts, config that matters), each external call's outcome (host, status, attempt, duration), each item's final outcome, run finished with counts. Drop "Processing row...", "Charging customer...", "Done".
3. **Say what state things are in.** `charged=false`, `sent=unknown`, `rows_written=812 of 1000`. After a timeout the outcome may be unknown: log that, never "failed" if it may have gone through.
4. **Levels mean something.** ERROR: someone must act (an item was not done). WARNING: handled, but worth seeing (a retry, a skip, a decline). INFO: business events. DEBUG: off by default. A retry that recovers is not an ERROR.
5. **A stack trace only for the unexpected.** Expected failures (HTTP errors, bad input, declines) get one line with the reason. Unexpected exceptions keep their traceback, inside the same event.
6. **Never log secrets or personal data.** No headers, no full payloads, no request or row dumps, no emails or card tokens: log ids, and the host instead of the URL with credentials.
7. **End with the truth.** The last line says what happened: `charged=37 declined=1 failed=1 skipped=1`, at ERROR if anything failed. Never "completed successfully" unconditionally.
8. **Machine-readable.** JSON lines (or logfmt) with UTC ISO timestamps, so `grep A-1042` and `jq 'select(.level=="error")'` both work.

Keep behaviour identical while fixing the logging unless the user asks for more; mention behaviour problems you notice (exit 0 after failures, no idempotency key on retries) separately.

### 5. Re-run and read the answers

Re-run until every question is answered and nothing leaks or misleads, then run with `--show` and **read the line that answers each question**. A regex can match a line that doesn't really answer it (an id and a "503" from a retry when the question was about the final outcome). Tighten the pattern or the log line and run again.

Also look at the volume: lines per item in the normal case should be about one.

### 6. Report

```
## On-call drill: nightly charge job

15 questions over 2 incidents. Before: 1 answered. After: 15 of 15.

|                    | Before                                  | After |
|--------------------|-----------------------------------------|-------|
| questions answered | 1 of 15                                 | 15 of 15 |
| log lines          | 746                                     | 165 |
| stack traces       | 43 (for expected 402s and 503s)         | 0 |
| leaked             | card tokens x158, emails x158, API key x78 | nothing |
| misleading         | "Job completed successfully" after an outage | run_finished charged=0 failed=39 at ERROR |

Example, "was A-1042 charged?":
  before: ERROR:__main__:Failed to process order A-1042: Max retries exceeded   (+ traceback)
  after:  {"level":"error","event":"charge_failed","order_id":"A-1042","attempts":3,"status":503,"charged":false,...}
```

Then say what wasn't changed: behaviour (exit codes, retries), log shipping, dashboards, alerts.

## Scope

- Any language: the drill only runs a command and reads its output (`log_files` for programs that write to files).
- Services: run them with a script that sends a few requests and stops the server, or test one handler through a small CLI wrapper.
- This makes the logs answer questions; it doesn't set up shipping, retention, dashboards or alerts. Suggest alerts on the ERROR events if there are none.
