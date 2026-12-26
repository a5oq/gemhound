# Contributing

Bug reports with a real request are the most useful contribution: what you asked, what came back, and what should have.

## Setup

There are no dependencies. Python 3.9 or later is enough.

```sh
python -m unittest discover -s tests -t .
uvx ruff@0.8.0 check .
```

Tests never use the network. Live checks are separate, and slow without `GITHUB_TOKEN`:

```sh
python evals/live.py detection
python evals/live.py discovery-heldout
```

## Rules

- Standard library only. A new dependency needs a very good reason.
- Never run code from a candidate project outside the sandbox.
- A status or score must come from something recorded. No hard-coded verdicts about named projects.
- Text from outside goes through `clean()` before it is printed.
- If a source cannot be used, say so. Do not fake results.
- A fix comes with a test that fails without it.
- Do not tune ranking against `evals/discovery-heldout.json`. If you do use it, move those cases to `discovery.json` and write new ones.

## Adding a search source

1. Write a function in `skills/gemhound/scripts/ghlib/providers.py` that takes the client, a query and a limit, and returns a list of results.
2. Add one line to `PROVIDERS` there.
3. Add a recorded response to `tests/test_discover.py`.
4. Run `gemhound doctor` and a real search.

The source must allow this use, and work without a key or be optional.

## Changing the skill text

Keep `SKILL.md` short, since it is loaded on every use. Details belong in `references/`. Tests check its size, its links, and that every command it mentions exists.
