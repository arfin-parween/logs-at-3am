# Contributing

Thanks for helping out! First-time contributors are welcome.

## Pick something to work on

- Look for issues labelled [`good first issue`](https://github.com/arfin-parween/logs-at-3am/issues?q=is%3Aopen+label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/arfin-parween/logs-at-3am/issues?q=is%3Aopen+label%3A%22help+wanted%22). If there are none, open one with your idea or the bug you found.
- Comment on the issue before you start, so two people don't do the same work.
- For anything bigger than a small fix, wait for an answer before you write the code.

## Set up

You need Python 3.8 or newer. If `python3` isn't found, use `python`, or the other way round. There's nothing to install. Fork the repo on GitHub, then:

```bash
git clone https://github.com/<your-username>/logs-at-3am
cd logs-at-3am
git switch -c my-change
```

## Check your change

The example has a broken version and a fixed one. Run the check on both, each time from the top folder of the repo.

The broken version:

```bash
cd examples/nightly-charges
python3 ../../scripts/oncall.py oncall.json
```

You should see **1 of 15** questions answered.

The fixed version:

```bash
cd examples/nightly-charges
python3 ../../scripts/oncall.py oncall.json --workdir after
```

You should see **15 of 15**, and `Leaked: nothing`.

Then run `git status` to confirm that only the files you meant to change have changed.

## Open a pull request

- Keep each PR to one fix or feature.
- Write `Fixes #<issue number>` in the description if it closes an issue.
- Say what you changed and paste the last lines of both checks.
- If you change an option or the output, update `SKILL.md` and `README.md` too.

## Guidelines

- Never print a full secret or card number, not even in the report that says one leaked.
- The scripts use only what comes with Python. Please don't add dependencies.
- Keep it working on Windows, macOS and Linux.

## Where things are

| Path | What it is |
|---|---|
| `SKILL.md` | The instructions Claude follows |
| `scripts/oncall.py` | Runs a job, breaks it, and answers on-call questions from the logs |
| `references/` | Details Claude reads when it needs them |
| `examples/nightly-charges` | The demo from the README |
| `evals/` | Test cases for the skill itself |
