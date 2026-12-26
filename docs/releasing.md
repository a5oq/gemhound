# Releasing

## Before the first release

1. Turn on private vulnerability reporting in the repository's security settings.
2. Wait for CI to pass on every system, including the sandbox job.

## Each release

1. Set the version in `skills/gemhound/scripts/ghlib/__init__.py`, `skills/gemhound/SKILL.md` and `.claude-plugin/plugin.json`. A test checks that they agree.
2. Date the entry in `CHANGELOG.md`.
3. Run the tests and `python evals/live.py detection`.
4. Push a tag such as `v0.1.0`. The workflow tests, packages `gemhound.skill` with a checksum, and creates the release.
