# Installation and removal

You need Python 3.9 or later and an internet connection. Git is needed to read source code. Docker or Podman is optional, for sandbox tests.

## Claude Code plugin

```sh
claude plugin marketplace add a5oq/gemhound
claude plugin install gemhound@gemhound
```

Update with `claude plugin update gemhound@gemhound`. Remove with `claude plugin uninstall gemhound@gemhound`, then `claude plugin marketplace remove gemhound`.

## Copying the folder

macOS and Linux:

```sh
git clone https://github.com/a5oq/gemhound
mkdir -p ~/.claude/skills
cp -r gemhound/skills/gemhound ~/.claude/skills/
```

Windows PowerShell:

```powershell
git clone https://github.com/a5oq/gemhound
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse gemhound\skills\gemhound "$HOME\.claude\skills\"
```

For one project only, copy it to `.claude/skills/` inside that project. To update, delete the old folder and copy the new one. To remove it, delete `~/.claude/skills/gemhound`.

## Other agents

The folder follows the open [Agent Skills](https://agentskills.io) format, and the [skills](https://skills.sh) installer can place it for many agents:

```sh
npx skills add a5oq/gemhound
```

Only Claude Code was used during development.

## Claude apps

Each release has a `gemhound.skill` file, which can be uploaded where the app manages skills. The skill needs code execution with internet access. Where network access is limited to certain sites, most sources will fail, and `doctor` shows which.

## Check that it works

```sh
python ~/.claude/skills/gemhound/scripts/gemhound.py doctor
```

This lists each source, the GitHub quota, Git and the container runtime.

## Removing what it stored

Searches, cached responses and cloned source are in `~/.cache/gemhound`. Delete them before removing the skill:

```sh
python ~/.claude/skills/gemhound/scripts/gemhound.py clean --all
```

If you made a settings file, delete `~/.config/gemhound` too. Nothing else is written outside the skill folder, apart from reports you ask for.
