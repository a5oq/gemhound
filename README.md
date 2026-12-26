![Gemhound: a hound following a trail through repositories to a glowing gem](docs/images/banner.jpg)

# Gemhound

**A Claude Code skill that finds software that already solves your problem, then checks it before recommending it.**

Ask in plain words. Gemhound searches GitHub, GitLab, package registries, skill and MCP directories, Hugging Face and developer discussions, reads the source code of the finalists, and gives you a ranked answer in which every claim traces back to something it checked.

```text
Find me a background job queue for Node that only needs Postgres.
Is there something better than react-beautiful-dnd?
Which MCP servers would help with this codebase?
Is this repo safe to use at work? https://github.com/owner/project
Deep research: an open-source replacement for Calendly we can host ourselves.
```

- **Free.** No API keys, accounts or paid services.
- **Small.** Python 3.9 or later, standard library only. Nothing to install besides the skill.
- **Careful.** It reads code without running it. Tests run only in a container, and only after you agree.

## Install

As a Claude Code plugin:

```sh
claude plugin marketplace add a5oq/gemhound
claude plugin install gemhound@gemhound
```

Or copy the skill folder yourself:

```sh
git clone https://github.com/a5oq/gemhound
mkdir -p ~/.claude/skills
cp -r gemhound/skills/gemhound ~/.claude/skills/
```

Then ask Claude for something, or type `/gemhound` (`/gemhound:gemhound` for the plugin). Windows commands, other agents, updating and removal are in [docs/installation.md](docs/installation.md).

## What an answer looks like

This is part of a real run from 26 December 2026. The full output is in [docs/examples/postgres-job-queue.md](docs/examples/postgres-job-queue.md).

> **Need:** background job queue for a Node.js app that uses only PostgreSQL, no Redis
>
> | | Project | Score | Verification | Confidence |
> |---|---|---:|---|---|
> | Best overall | graphile/worker | 88.8 | Source-code inspected | Medium (62) |
> | Alternative | timgit/pg-boss | 87.2 | Independently verified | High (70) |
> | Alternative | taskforcesh/bullmq | 82.7 | Source-code inspected | Medium (55) |
>
> **This is close to a tie** (1.6 points). The winner stayed first in 21 of 22 alternative weightings; timgit/pg-boss would win in the others.

Three things that run turned up:

- BullMQ, usually described as Redis-only, has had a PostgreSQL backend since 30 July 2026. It was in the source and the docs, but not in most comparison articles.
- One team lost 92% of one kind of job with pg-boss, because `send()` returns `null` without an error when a queue policy rejects a job. That went into the drawbacks, with its source.
- Nothing was executed, and the report says so for every project.

## How it differs from asking an AI to search

Web search is good at naming projects. It is poor at telling you whether they are alive, original, legal to use, or real. Gemhound uses both.

Measured on 15 requests with 39 expected projects, written down before the first run:

| | Expected projects found |
|---|---:|
| Plain web search, one query per request | 32 of 39 |
| Gemhound's search tool alone, quick mode | 29 of 39 |
| Both together, which is what the skill does | 37 of 39 |

So the search tool does **not** beat web search at naming famous projects. The gain comes from combining them, and from what happens next. Of the 67 GitHub repositories that web search linked to directly, 11 were live, original projects with a commit in the past year. The rest were mostly forks, along with abandoned, archived and missing repositories.

On 17 repositories with known problems or none, `verify` classified 16 correctly at first and all 17 after a fix. They include invented names, archived and deprecated projects, restrictive licences and healthy projects.

The samples are small, and the author picked the cases. [docs/evaluation.md](docs/evaluation.md) has the method, the misses and the commands to repeat it.

## How it works

```mermaid
flowchart LR
  A[Your need] --> B[Discover<br/>many sources at once]
  W[Claude's own<br/>web search] --> B
  B --> C[Verify<br/>alive, licence, advisories]
  C --> D[Inspect<br/>clone and read, never run]
  D --> E[Outside evidence<br/>reviews, benchmarks]
  E --> F[Score and report]
  D -. only if you agree .-> S[Sandbox test<br/>in a container]
  S -.-> F
  C & D & E & S --> L[(Evidence log)]
  L --> F
```

Claude supplies the judgement: what you need, and which project meets it. The bundled tool does the searching and checking, and keeps a log. Verification status, confidence and most scores are computed from that log, so a project cannot be called tested unless a test ran.

| Status | Meaning |
|---|---|
| Successfully tested | ran and passed in the sandbox |
| Independently verified | confirmed by two or more outside sources |
| Source-code inspected | cloned and read |
| Documentation verified | the docs were fetched and confirmed |
| Unverified | metadata at most |
| Broken or abandoned | missing, archived, deprecated or long dead |

Stars are shown but add nothing to a score. Quality and confidence are separate numbers. Weights and reasoning: [docs/how-it-works.md](docs/how-it-works.md).

## Modes

| Mode | Used for | Candidates verified | Source inspected |
|---|---|---|---|
| Quick | common needs | 4 to 6 | 2 |
| Deep | production choices, comparisons | 8 to 12 | 5 |
| Extreme | choices that are costly to reverse | 15 to 20 | 8, plus sandbox tests |

Claude picks one. Say "quick", "deep" or "extreme" to choose yourself.

## Using the tool without an agent

```sh
python skills/gemhound/scripts/gemhound.py doctor
python skills/gemhound/scripts/gemhound.py discover --need "Job queue on Postgres" --kind library -q "job queue" -q "postgres jobs"
python skills/gemhound/scripts/gemhound.py verify timgit/pg-boss graphile/worker
python skills/gemhound/scripts/gemhound.py inspect timgit/pg-boss
```

## Known limits

- Reddit, YouTube, Product Hunt, blogs and forums are covered by Claude's web search, not by the tool, because they offer no free search API. Without a web search tool those sources are missing.
- PyPI has no search API either, so Python packages are found through GitHub and discussions.
- GitHub allows ten searches a minute without a token. Deep searches pause for that. A [token](docs/configuration.md) removes most of the wait.
- The source scan matches patterns. It is not a security audit and can miss malicious code.
- Sandbox tests need Docker or Podman.

## More

[Installation and removal](docs/installation.md) · [Configuration](docs/configuration.md) · [Troubleshooting](docs/troubleshooting.md) · [How it works](docs/how-it-works.md) · [Evaluation](docs/evaluation.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

Questions about releasing: [docs/releasing.md](docs/releasing.md)

[MIT licence](LICENSE)
