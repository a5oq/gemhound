# Troubleshooting

Start with `gemhound doctor`. In these docs `gemhound` stands for `python <skill folder>/scripts/gemhound.py`.

| Problem | Cause and fix |
|---|---|
| Claude does not use the skill | Type `/gemhound` followed by your request. If the command is unknown, start a new session and check that `~/.claude/skills/gemhound/SKILL.md` exists. |
| `python3` not found | On Windows use `python` or `py -3`. |
| "waiting 55s for GitHub's search quota" | GitHub's limit without a token. It continues on its own. A [token](configuration.md) shortens the wait. |
| "GitHub search failed" | Usually the same limit, or no network. Run the search again before trusting the result. |
| One source shows an error | The others still count. Codeberg and PullPush fail often. Skip one with `disabled_providers`. |
| A source is refused as a private address | The tool does not open local or internal addresses. If your DNS maps public sites to private addresses, set `HTTPS_PROXY`. |
| Certificate errors on macOS | With Python from python.org, run its `Install Certificates.command` once. |
| "too large to clone" | Raise `max_clone_mb`. |
| "no container runtime" | Install and start Docker or Podman. Everything else works without it. |
| A sandbox test fails | Often the test command. Read the output, and check the image has the needed language version. |
| Antivirus flags a file | `source.py` contains the text patterns it searches for, such as reverse shell commands. They are only used for matching. |
| Results look stale | Responses are kept for 12 hours. `gemhound clean --all` clears them. |

Still stuck? Open an issue with the output of `doctor`. It contains no secrets, but look before posting.
