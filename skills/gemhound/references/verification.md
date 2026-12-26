# Verification

## Statuses

The tool works out the status from recorded evidence. It cannot be set by hand.

| Status | What earned it |
|---|---|
| Successfully tested | a sandbox test ran and passed |
| Independently verified | two or more outside sites describe it as a review, benchmark, video or real use |
| Source-code inspected | the code was cloned and read |
| Documentation verified | a docs page was fetched and confirmed |
| Unverified | metadata at most |
| Broken or abandoned | missing, archived, deprecated, or no commits for three years |

Confidence is a separate number from 0 to 100: metadata 20, source 25, upstream CI passing 10, sandbox up to 30, independent sources up to 15. A strong project that nobody tested can score 85 for quality with a confidence of 50. Report both.

## Flags that need judgement

- `STALE`: fine for a small, finished library; a problem for anything tied to a changing API.
- `MAINTAINER_NOTICE`: the README itself warns about the project's state, such as maintenance mode or not for production. Quote it to the user.
- `NO_LICENSE`: the user has no legal right to reuse the code. Usually rules it out for work.
- `NOT_OPEN_SOURCE`, `CUSTOM_LICENSE`: open the licence file and say what it forbids.
- `MALWARE`: the current release is on record as malicious. Warn the user, even if they did not ask about it.
- `PAST_MALWARE`: an earlier release was hijacked. Not proof against the current one. Say which versions to avoid and suggest pinning.
- `VULNERABLE`: look the advisory up. It may affect only an unused feature.
- `PACKAGE_MISMATCH`: the package may belong to someone else. Find the official install command.
- `STAR_ANOMALY`: many stars with few forks or watchers. A hint, not proof. Give the stars no weight.
- `ISSUES_IGNORED`: read a few recent issues to see whether real bugs are left waiting.

## Reading findings

The scan matches patterns, so it reports things that are harmless and can miss things that are not. "No findings" is not a security audit, and must not be described as one.

- `HIGH`: open the file at that line. If it is harmless, record why in the assessment under `cleared`, keyed by the finding's id. If you cannot explain it, leave it, and the project is ruled out.
- `MEDIUM`: mention it if it affects how the user should install or run the project.
- For skills and MCP servers, also read every bundled script, hook and command that runs on load. They act with the user's permissions.

Signs of trouble that a pattern cannot catch: a README much larger than the code, commits all made within a day or two, functions that return fixed values, tests that assert nothing, an install step that fetches a program from an unrelated domain.

## Sandbox tests

`sandbox` copies the checkout into a container that has no capabilities, a read-only system, limits on memory, processor and processes, and no access to the user's files or environment variables. Setup runs with network access, because dependencies must be downloaded. The test itself runs without it.

1. Inspect first. The tool refuses otherwise.
2. Choose a small official image that matches the project, such as `python:3.12-slim` or `node:22-slim`. Work directory is `/work`; the user is not root.
3. Test the feature the user needs, not just `--version`. Use `--expect` with a pattern that appears only if it worked.
4. Show the user the exact command and ask. Add `--approved` after they agree.

```bash
gemhound sandbox owner/repo --image python:3.12-slim \
  --setup "pip install --target /work/.deps ." \
  --test "PYTHONPATH=/work/.deps python -c 'import pkg; print(pkg.parse(\"a=1\"))'" \
  --expect "'a': '1'" --approved
```

A failed test may be your command's fault. Read the output and correct it once or twice. If the project itself is broken, set `sandbox_failure_is_real` in the assessment with the reason.

A container is strong isolation but not perfect, and setup can reach the network. Do not use it for code you believe is malicious.

If no container runtime is available, say that hands-on testing was not possible. Do not run the code directly instead.

## Outside evidence

```bash
gemhound evidence owner/repo https://example.org/review --kind review --claim "Used in production for a year; slow above 10k rows"
```

- `CONFIRMED`: the page loads and is about the project, or names it at least three times. It says nothing about whether the page is right, so read it before you cite it.
- `BRIEF-MENTION`: the page is mostly about something else. It adds no confidence. Read the printed title before citing it.
- `UNREACHABLE`: the site blocks scripts, as Reddit does. You may cite it if you read it through web search, but it adds no confidence.
- `NOT-MENTIONED`, `MISSING`: do not cite it.

Pages by the project's own authors are marked and do not count as independent. Be wary of listicles that copy READMEs, vendor comparisons and generated reviews. A detailed complaint from a real user is worth more than ten of them.
