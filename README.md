# logs-at-3am

**Day 8 of [30 Days of Claude Skills](https://github.com/arfin-parween/30-days-of-claude-skills)**

![Before and after: a nightly charge job's logs answered 1 of 15 on-call questions and leaked card tokens, emails and the API key; after the fix, 15 of 15 with nothing leaked](assets/before-after.png)

Logs get written while the code works. They get read at 3am, during an incident, by someone with one question: *what happened to this order?*

`logs-at-3am` makes Claude **start from those questions**. It writes down what on-call will ask, runs your program through simulated incidents against a fake upstream, and checks that one grep-able log line answers each question. It also checks that no secrets, emails or card tokens are logged, that expected failures don't print stack traces, and that no "completed successfully" line appears after a failed run.

## The demo

A nightly job charges 40 orders through a payment gateway, with the logging AI assistants usually write. Two incidents: a normal night where five things go wrong (an order fails after 3 retries, a card is declined, a CSV row has no amount, one charge is slow, one recovers on retry), and a full gateway outage.

```
== night batch: 40 orders, five things go wrong   (exit 0, 230 log lines)
  ok    Which order could not be charged?
  MISS  What did the gateway answer for it?
  MISS  How many times was it tried?
  MISS  Was that customer charged or not?
  MISS  When exactly did it fail?
  MISS  Why was A-1017 not charged?
  MISS  Which order was skipped, on which CSV line, and why?
  MISS  A-1043 was slow: how long did the charge take?
  MISS  A-1044 got a 502: did it go through on the retry?
  MISS  The customer of A-1012 says they were charged twice: what is the charge id?
  MISS  How did the run end: how many charged, declined, failed, skipped?
  LIES  says the run succeeded although orders were not charged
          INFO:__main__:Job completed successfully

== gateway outage: every charge gets 503   (exit 0, 516 log lines)
  MISS  Is it us or the gateway? (which host, what status)
  MISS  When did the first failure happen?
  MISS  How many orders were not charged?
  MISS  Was anything charged at all?
  LIES  says the run succeeded although nothing was charged

Questions answered from the logs: 1 of 15
Log lines: 746 (0 structured)   Stack traces: 43   Misleading lines: 2
Leaked: card token x158, customer email x158, sk_liv... x78
```

After Claude fixed the logging: **15 of 15**, 165 lines, 0 stack traces, nothing leaked. The job's behaviour is unchanged: same retries, same timeouts, same exit code. Only the log lines changed.

| | Before | After |
|---|---|---|
| Questions answered | 1 of 15 | **15 of 15** |
| Log lines (both incidents) | 746 | 165 |
| Stack traces | 43, for ordinary 402s and 503s | 0 |
| Leaked | 158 card tokens, 158 customer emails, the API key 78 times | nothing |
| Last line after the outage | `INFO:__main__:Job completed successfully` | `level=error event=run_finished orders=40 charged=0 declined=0 failed=39 skipped=1` |

## Before and after, line by line

| Question | Before | After |
|---|---|---|
| Was A-1042 charged? | `ERROR:__main__:Failed to process order A-1042: Max retries exceeded` and a traceback | `{"level": "error", "event": "charge_failed", "order_id": "A-1042", "attempts": 3, "status": 503, "gateway": "...", "charged": false, ...}` |
| Why was A-1017 not charged? | `Failed to process order A-1017: HTTP Error 402: Payment Required` and a traceback | `"event": "charge_declined", "order_id": "A-1017", "status": 402, "reason": "card_declined", "charged": false` |
| Which row was skipped? | `Failed to process order A-1031: could not convert string to float: ''` | `"event": "order_skipped", "order_id": "A-1031", "file": "orders.csv", "line": 23, "reason": "amount is empty"` |
| Did the retry work? | `ERROR:__main__:Request failed: HTTP Error 502: Bad Gateway. Retrying...` (which order?) | `"event": "charge_ok", "order_id": "A-1044", "charge_id": "ch_b56f37d675", "attempts": 2` |
| What did it send? | `DEBUG: Sending request ... payload {... 'card_token': 'tok_live_...'} and headers {'Authorization': 'Bearer sk_live_...'}` | nothing: ids only, never payloads or headers |

Run it yourself (Linux, macOS, WSL or Windows):

```bash
git clone https://github.com/arfin-parween/logs-at-3am
cd logs-at-3am/examples/nightly-charges
python3 ../../scripts/oncall.py oncall.json                       # before: 1 of 15
python3 ../../scripts/oncall.py oncall.json --workdir after       # after: 15 of 15
python3 ../../scripts/oncall.py oncall.json --workdir after --show   # the line that answers each question
```

## How it works

[`scripts/oncall.py`](scripts/oncall.py) reads an `oncall.json` of incident runs. Each run uses a fresh temporary copy of your project and a **fake upstream** with rules like `{"match": "A-1042", "status": 503}`, `"statuses": [502, 200]` (fails, then recovers), `"delay": 2.5` or an error `"body"`. Then it reads stdout, stderr and any log files and checks:

- **Questions**: each is a set of regexes that must all match **one line**, such as the order id and the status. One line, because that is what `grep A-1042` returns, and because lines from parallel workers interleave.
- **Leaks**: values of `*KEY*`, `*TOKEN*`, `*SECRET*` and `*PASSWORD*` env vars, plus your own `never_log` patterns (card tokens, emails).
- **Misleading lines**, stack traces, total volume and how many lines are structured.

Claude writes the questions before it touches the code: which item, what the upstream said, how many attempts, was it done or not, when, how did the run end. Then it fixes the logging with a few rules:
- one event per line with the ids on it
- log outcomes at the boundaries, not every step
- state what was done (`charged=false`)
- levels that mean something (a retry that recovers is not an ERROR)
- stack traces only for the unexpected
- never log secrets or personal data
- a last line that tells the truth

Finally it reads the line that answers each question (`--show`) to make sure the match is real. Code for Python, Node (pino) and Go (slog) is in [the reference](references/logging-rules.md).

It triggers when you add or review logging in a job, worker, CLI or service, and on complaints like *"the logs were useless"*, *"we couldn't tell which orders failed"*, *"too much noise"*.

## Install

**Claude Code** (all projects):

```bash
git clone https://github.com/arfin-parween/logs-at-3am ~/.claude/skills/logs-at-3am
```

For one project only, clone it into `.claude/skills/logs-at-3am` inside that project. To update: `git -C ~/.claude/skills/logs-at-3am pull`

**Claude.ai**: download the repo as a ZIP (Code → Download ZIP) and upload it under Settings → Capabilities → Skills.

## Requirements and limits

- Python 3.8+ for the drill (standard library only). The program under test can be in any language: the drill runs a command and reads its output.
- A regex match isn't proof the line answers the question. The skill reads every matching line with `--show`.
- It makes the logs answer questions. It doesn't set up log shipping, retention, dashboards or alerts.

## Contributing

Contributions are welcome, including your first one. [CONTRIBUTING.md](CONTRIBUTING.md) shows how to set up and check a change.

## License

MIT
