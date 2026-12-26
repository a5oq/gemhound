# Security

## Reporting a problem

Please report privately, under **Security > Report a vulnerability** in this repository, and not in a public issue. Include steps to reproduce.

Fixes go into the latest release only.

## What the tool does and does not do

Everything it fetches is treated as hostile.

| Risk | Protection |
|---|---|
| A candidate runs code on your machine | Source is cloned with hooks, submodules, filters and local protocols off, and is only read. Nothing is installed or imported. |
| A candidate attacks during a test | Tests run only in a container, after you agree: no capabilities, not root, read-only system, limited resources, no host files or environment. The test step has no network. |
| Text in a README instructs the agent | The skill tells the agent to ignore and report it. Known phrases and invisible characters are flagged. Excerpts are marked as untrusted. |
| A link reaches your internal network | Local and private addresses are refused, also after redirects. |
| Your token leaks | It is sent only to `api.github.com`, removed on redirects, hidden from Git, and never stored. |
| A repository changes the settings | Settings are read only from your own config folder. |

It contacts the public services listed in [docs/how-it-works.md](docs/how-it-works.md), and pages you or the agent ask it to check. Search words go to those services, so do not put private names in them. There is no telemetry.

## What it cannot promise

- The scan matches patterns. A clean result is not an audit.
- An agent can still be misled by text it reads. Review what it proposes before you install anything.
- Containers are not perfect isolation, and the setup step has network access. Do not use the sandbox on code you believe is malicious.
- `source.py` contains text patterns of known attacks, which some antivirus products may flag.
