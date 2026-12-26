# Evaluation

Unless a line says otherwise, numbers are from 26 December 2026, without a GitHub token, on one Windows machine. Live services change, so a rerun will differ. The cases are in [evals/](https://github.com/a5oq/gemhound/tree/main/evals), and you can repeat the runs:

```sh
python evals/live.py detection
python evals/live.py discovery
python evals/live.py discovery-heldout
```

## Finding the projects an expert would expect

Each request has a short list of well-known projects that a good search should surface. The lists were written before the first run. A project counts only if it is in the 15 candidates that quick mode prints.

| Set | Requests | Plain web search | Search tool alone | Both |
|---|---:|---:|---:|---:|
| Used while improving the ranking | 8 | 18 of 21 | 17 of 21 | 20 of 21 |
| Never used for tuning, first run | 7 | 14 of 18 | 12 of 18 | 17 of 18 |
| Total | 15 | 32 of 39 (82%) | 29 of 39 (74%) | 37 of 39 (95%) |

The second row is the fairer guide to new requests. On the first set the tool scored 14 before the ranking was improved. One of its 17 hits comes from accepting a project under its new name, after `calcom/cal.com` was renamed.

"Plain web search" is one query per request in Claude Code's web search, giving credit for any mention in the results or their summary. That is generous to web search: a mention does not say whether the project is alive.

What the tool missed on the unseen requests: Passbolt, Typer, Python Fire, Statping-ng, Ollama and Jan. Most describe themselves in words the request did not use. This is why the skill tells Claude to run its own web search as well.

## Quality of the links

Web search linked directly to 67 different GitHub repositories across the 15 requests. Each was looked up:

- 11 were live, original projects with a commit in the past year. One of those is an unmarked copy with no stars.
- The other 56 were forks, or were archived, missing, renamed, inactive for over a year, or had no public metadata.

An assistant that follows up carefully would discard many of these. The figure shows how much checking the raw results need, not how a careful assistant would answer.

## Catching bad projects

`verify` ran on 17 repositories: two invented names, five dead or deprecated projects, two under licences that are not open source, one that moved, one AGPL project and six healthy ones. The first run got 16. It missed create-react-app, which is deprecated only in its README, so README notices are now read. It now gets all 17, in about four seconds. Because that fix was made for one of these cases, 17 of 17 is not an unbiased result.

## Full requests

| Request | What happened |
|---|---|
| Postgres-only job queue for Node | [Full report](examples/postgres-job-queue.md). Near tie, reported as one |
| Firmware to play Netflix on a 1995 Tamagotchi | Prints that nothing describes the need well, and shows only distant matches |
| Something better than react-beautiful-dnd | Flags it as archived and deprecated, and lists react-dnd, Pragmatic drag and drop and dnd-kit first |
| Networking library for Unity | All seven established libraries were in the list |

Running real requests exposed these faults, all fixed and covered by tests:

- A stranger's repackaged npm package was shown as a project's official package.
- An article that named a project once, in passing, counted as evidence for it.
- A hand-written verdict could contradict the computed winner without a warning.
- Kaneo, a healthy project, was blocked because its agent skills quote a prompt-injection phrase as an example.

## Speed and size

| Step | Time |
|---|---|
| Quick search, no waiting for quota | 2 to 8 seconds, once 18 |
| Verify 3 projects, empty cache | 6 seconds |
| Inspect 3 projects, including download | 10 seconds |

Quick mode uses GitHub searches that count against a limit of ten a minute without a token. A second search within the same minute can wait up to a minute.

Claude Code's own estimate (`claude plugin details`) is about 230 tokens in every session for the description, and 1,900 when the skill runs. Reference files load only when needed.

## Acceptance criteria

These targets were settled during development, not before it.

| Target | Result | Met |
|---|---|---|
| Tool and web search together find 90% of expected projects | 37 of 39 | yes |
| Tool alone finds 80% on unseen requests | 12 of 18 (67%) | **no** |
| 95% of the check cases classified correctly | 17 of 17 | yes |
| No healthy project ruled out | 0 of 6 | yes |
| Status cannot be claimed without a recorded check | enforced and tested | yes |
| Quick search under 10 seconds, without quota waits | 1 of 15 took 18 seconds | **no** |
| Under 300 tokens in every session | about 230 | yes |
| Unit tests pass on Python 3.9, 3.12 and 3.14 | Windows and Linux: all. macOS: 3.9 and 3.12; GitHub had no machine free for 3.14 | partly |
| Sandbox passes its tests with a real container | Docker on Linux, in CI | yes |
| Installs and uninstalls cleanly | plugin on Windows; copy and `npx skills` installed | yes |

## What was not measured

- Whether final recommendations are better than those of an assistant without the skill. That needs blind judging by people who did not write it.
- Sandbox tests on a real project. The development machine had no container runtime. CI runs the sandbox against small sample projects on Linux.
- Whether Claude starts the skill by itself for every suitable request.
- YouTube search with an API key, which has only been tested against recorded responses.
- Live searches on macOS and Linux. CI runs the unit tests there, not the searches.
- Other agents than Claude Code.
