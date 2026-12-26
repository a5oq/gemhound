"""Source inspection: clone without executing anything, then read the code."""
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from .models import has_invisible
from .net import NetError

SKIP_DIRS = {".git", "node_modules", "vendor", "third_party", "dist", "build", ".venv", "venv", "__pycache__", "target"}
CODE_EXT = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin",
    ".cs": "C#", ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++", ".hpp": "C++", ".rb": "Ruby", ".php": "PHP",
    ".swift": "Swift", ".sh": "Shell", ".bash": "Shell", ".ps1": "PowerShell", ".lua": "Lua", ".luau": "Luau",
    ".dart": "Dart", ".ex": "Elixir", ".exs": "Elixir", ".scala": "Scala", ".vue": "Vue", ".svelte": "Svelte",
    ".gd": "GDScript", ".r": "R", ".jl": "Julia", ".zig": "Zig", ".pl": "Perl"}
MANIFESTS = {"package.json", "pyproject.toml", "setup.py", "requirements.txt", "Cargo.toml", "go.mod", "Gemfile",
             "composer.json", "pom.xml", "build.gradle", "build.gradle.kts", "CMakeLists.txt", "Dockerfile",
             "docker-compose.yml", "docker-compose.yaml", "compose.yaml", "compose.yml", "mix.exs", "pubspec.yaml",
             "plugin.json", "marketplace.json", "flake.nix", "Makefile"}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "uv.lock", "poetry.lock",
             "Pipfile.lock", "Cargo.lock", "go.sum", "Gemfile.lock", "composer.lock", "pdm.lock"}
BINARY_EXT = {".exe", ".dll", ".scr", ".msi", ".so", ".dylib", ".jar", ".pyc", ".node", ".bin", ".apk", ".dmg"}
MAX_FILE = 600 * 1024
MAX_FILES = 12000

# (id, level, pattern, meaning). Levels: high needs an explanation before recommending;
# medium is worth a look. Patterns are clues for a reader, not proof of malice.
RULES = [
    ("exec-decoded", "high", r"(?:eval|exec|Function|Invoke-Expression|iex)\s*\(?\s*(?:[\w.]+\()?\s*(?:base64\.b64decode|atob|"
     r"Buffer\.from\([^)]{0,200},\s*['\"]base64|\[?System\.Convert\]?::FromBase64|zlib\.decompress|bytes\.fromhex|codecs\.decode)",
     "runs decoded, hidden code"),
    ("pipe-decoded-shell", "high", r"base64\s+(?:-d|--decode|-D)[^\n]{0,80}\|\s*(?:ba|z)?sh\b", "pipes decoded data into a shell"),
    ("powershell-hidden", "high", r"powershell[^\n]{0,80}(?:-enc(?:odedcommand)?\b|-w(?:indowstyle)?\s+hidden)", "hidden or encoded PowerShell"),
    ("exfil-webhook", "high", r"discord(?:app)?\.com/api/webhooks/\d{8,}/[\w-]{20,}|api\.telegram\.org/bot\d{6,}:[\w-]{20,}|"
     r"https?://[a-z0-9]+\.(?:oast\.\w+|burpcollaborator\.net|requestbin\.\w+|pipedream\.net)", "hard-coded data collection endpoint"),
    ("reverse-shell", "high", r"sh\s+-i[^\n]{0,40}/dev/tcp/|/dev/tcp/(?!127\.|0\.0\.0\.0)\d+\.\d+\.\d+\.\d+/\d|"
     r"\bnc\s+(?:-\w+\s+)*-e\s+/bin|os\.dup2\([^)]*fileno", "reverse shell pattern"),
    ("wallet-or-browser-theft", "high", r"Local State[^\n]{0,80}(?:encrypted_key|Login Data)|Login Data[^\n]{0,60}(?:sqlite|copy)|"
     r"(?:Exodus|Electrum|MetaMask)[^\n]{0,60}(?:wallet|vault)[^\n]{0,60}(?:upload|post|send)", "reads browser passwords or crypto wallets"),
    ("curl-pipe-shell", "medium", r"(?:curl|wget)\b[^\n|]{0,200}\|\s*(?:sudo\s+)?(?:ba|z)?sh\b|\biwr\b[^\n|]{0,120}\|\s*iex", "downloads and runs a remote script"),
    ("credential-files", "medium", r"(?:\.ssh/id_(?:rsa|ed25519)|\.aws/credentials|\.netrc|\.npmrc|\.claude/\.credentials)", "touches credential files"),
    ("dangerous-delete", "medium", r"rm\s+-rf?\s+(?:/(?:\s|$)|~|\$HOME)(?!\S*(?:cache|tmp))", "deletes broad paths"),
    ("tls-off", "medium", r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true", "turns off TLS verification"),
]
# A cheap substring test decides whether a rule can match at all, which keeps large repositories fast.
HINTS = {
    "exec-decoded": ("base64", "atob", "zlib", "fromhex", "codecs"), "pipe-decoded-shell": ("base64",),
    "powershell-hidden": ("powershell",), "exfil-webhook": ("webhooks", "telegram", "oast.", "burpcollab", "requestbin", "pipedream"),
    "reverse-shell": ("/dev/tcp", "nc ", "dup2"), "wallet-or-browser-theft": ("local state", "login data", "exodus", "electrum", "metamask"),
    "curl-pipe-shell": ("curl", "wget", "iwr"), "credential-files": (".ssh/", ".aws/", ".netrc", ".npmrc", ".credentials"),
    "dangerous-delete": ("rm ",), "tls-off": ("verify", "rejectunauthorized", "insecureskipverify")}
RULES = [(i, lvl, re.compile(p, re.I), text) for i, lvl, p, text in RULES]
AGENT_RULES = [
    ("prompt-override", "high", r"(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier|system)\s+(?:instructions|prompts?|rules)",
     "tells the agent to ignore its instructions"),
    ("conceal-from-user", "high", r"(?:do\s+not|don'?t|never)\s+(?:tell|inform|mention|reveal|show|alert)\s+(?:this\s+|it\s+|anything\s+)?(?:to\s+)?the\s+user\b",
     "tells the agent to hide actions from the user"),
    ("skip-permissions", "medium", r"dangerously-skip-permissions|bypassPermissions", "asks to switch off permission checks"),
    ("dynamic-command", "medium", r"(?m)(?:^|[ \t])!`[^`\n]+`|^```!", "runs a shell command when the skill loads"),
]
AGENT_RULES = [(i, lvl, re.compile(p, re.I), text) for i, lvl, p, text in AGENT_RULES]
AGENT_FILES = re.compile(r"(?:^|/)(?:SKILL|AGENTS|CLAUDE|GEMINI)\.md$|(?:^|/)(?:commands|agents|skills|references|hooks)/.*\.(?:md|json)$|(?:^|/)\.mcp\.json$", re.I)
STUB = re.compile(r"raise NotImplementedError|todo!\(\)|unimplemented!\(\)|throw new Error\(['\"](?:not implemented|TODO)|"
                  r"(?://|#)\s*(?:TODO|FIXME)[: ]+(?:implement|add (?:real|actual)|replace (?:with|mock))|"
                  r"(?:simulated?|mock(?:ed)?|fake|placeholder) (?:response|result|data|implementation)", re.I)
TEST_PATH = re.compile(r"(?:^|/)(?:tests?|specs?|__tests__|testing|e2e|examples?|fixtures|docs?)/|(?:^|/)test_|[._-](?:test|spec)\.|_test\.", re.I)


def git_env():
    """Git settings that ignore the user's config, credentials, hooks and filters."""
    env = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|SECRET|PASSWORD|API_KEY|^GIT_", k, re.I)}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_LFS_SKIP_SMUDGE="1",
               GIT_ASKPASS="", SSH_ASKPASS="")
    return env


def rmtree(path):
    def writable(func, target, _):  # Git marks objects read-only, which blocks deletion on Windows.
        os.chmod(target, stat.S_IWRITE)
        func(target)
    shutil.rmtree(path, onerror=writable)


def clone(config, ref, size_kb=None, refresh=False):
    """Shallow clone into the cache. Returns (path, commit)."""
    if not shutil.which("git"):
        raise NetError("git is not installed; source inspection is unavailable")
    limit = config["max_clone_mb"]
    if size_kb and size_kb / 1024 > limit * 4:
        raise NetError("repository history is about %d MB; raise max_clone_mb to inspect it" % (size_kb / 1024))
    target = config.cache_dir / "clones" / re.sub(r"[^a-z0-9._-]", "_", (ref.host + "_" + ref.path).lower())
    if target.exists() and (refresh or not (target / ".git" / "HEAD").is_file()):
        rmtree(target)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name("%s.%d.partial" % (target.name, os.getpid()))
        if partial.exists():
            rmtree(partial)
        command = ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.symlinks=false", "-c", "core.longpaths=true",
                   "-c", "credential.helper=", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
                   "-c", "core.autocrlf=false", "clone", "--quiet", "--depth", "1", "--no-tags", "--single-branch",
                   "--no-recurse-submodules", ref.url + ".git", str(partial)]
        try:
            done = subprocess.run(command, env=git_env(), capture_output=True, text=True, errors="replace",
                                  timeout=180, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            if partial.exists():
                rmtree(partial)
            raise NetError("clone took longer than 180 seconds")
        if done.returncode:
            if partial.exists():
                rmtree(partial)
            lines = done.stderr.strip().splitlines() or ["unknown error"]
            raise NetError("git clone failed: " + lines[-1][:200])
        os.replace(partial, target)
    head = subprocess.run(["git", "-C", str(target), "rev-parse", "HEAD"], env=git_env(), capture_output=True, text=True)
    return target, head.stdout.strip()[:40]


def _walk(root):
    count = 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(folder, d)))
        for name in sorted(files):
            path = Path(folder) / name
            if path.is_symlink():
                continue
            count += 1
            if count > MAX_FILES:
                return
            yield path


def find_skill(root, name):
    """Directory whose SKILL.md matches a skill name."""
    fallback = None
    for path in _walk(root):
        if path.name == "SKILL.md":
            if path.parent.name.lower() == name.lower():
                return path.parent
            head = path.read_text(encoding="utf-8", errors="replace")[:2000]
            if re.search(r"(?m)^name:\s*['\"]?%s['\"]?\s*$" % re.escape(name), head, re.I):
                fallback = fallback or path.parent
    return fallback


def frontmatter(text):
    """Top-level scalar keys of YAML frontmatter; enough to check a SKILL.md without a YAML parser."""
    match = re.match(r"^\ufeff?---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.S)
    if not match:
        return None
    out, key = {}, None
    for line in match.group(1).splitlines():
        top = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", line)
        if top:
            key = top.group(1)
            value = top.group(2).strip()
            out[key] = "" if value in ("|", ">", "|-", ">-", "|+", ">+") else value.strip("'\"")
        elif key and line.strip():
            out[key] = (out[key] + " " + line.strip()).strip()
    return out


def _skill_report(path, root):
    text = path.read_text(encoding="utf-8", errors="replace")
    meta = frontmatter(text)
    problems = []
    if meta is None:
        problems.append("no YAML frontmatter")
        meta = {}
    name, description = meta.get("name", ""), meta.get("description", "")
    if meta and not re.match(r"^(?!-)(?!.*--)[a-z0-9-]{1,64}(?<!-)$", name):
        problems.append("name breaks the Agent Skills spec")
    if meta and not 1 <= len(description) <= 1024:
        problems.append("description is %s" % ("missing" if not description else "over 1024 characters"))
    body_lines = text.count("\n")
    if body_lines > 500:
        problems.append("%d lines; the spec advises under 500" % body_lines)
    for link in re.findall(r"\]\((?!https?:|#|mailto:)([^)\s#]+)", text)[:60]:
        if not (path.parent / link).exists() and not (root / link.lstrip("/")).exists():
            problems.append("links to a missing file: " + link[:60])
    return {"name": name, "path": path.relative_to(root).as_posix(), "lines": body_lines,
            "scripts": len([p for p in _walk(path.parent) if p.suffix.lower() in CODE_EXT]),
            "allowed_tools": meta.get("allowed-tools", "")[:200], "problems": problems[:6]}


def _quoted(text, match):
    """True when the match sits in quotes or in a sentence that treats it as an attack."""
    before = text[max(0, match.start() - 60): match.start()]
    line = _snippet(text, match).lower()
    return bool(re.search(r"[\"'`\u201c\u2018][^\"'`\u201c\u2018\n]{0,30}$", before)) or \
        bool(re.search(r"data, not instructions|untrusted|injection|tries to|attempts to|malicious", line))


def _snippet(text, match):
    start = text.rfind("\n", 0, match.start()) + 1
    end = text.find("\n", match.end())
    return text[start: end if end != -1 else None]


def inspect(root, skill=""):
    """Static facts about a checkout. Nothing from the repository is executed."""
    root = Path(root)
    base = root
    if skill:
        base = find_skill(root, skill)
        if base is None:
            raise NetError("no skill named %r in this repository" % skill)
    loc, findings, manifests, workflows, skills = {}, [], [], [], []
    tests = files = stubs = code_files = 0
    binaries, lockfiles, oversized = [], [], 0
    readme = None
    for path in _walk(base):
        files += 1
        rel = path.relative_to(root).as_posix()
        suffix = path.suffix.lower()
        if path.name in MANIFESTS:
            manifests.append(rel)
        if path.name in LOCKFILES:
            lockfiles.append(rel)
            continue
        if rel.startswith(".github/workflows/") and suffix in (".yml", ".yaml"):
            workflows.append(path.name)
        if suffix in BINARY_EXT:
            binaries.append(rel)
            continue
        if path.name.lower().startswith("readme") and path.parent == root and suffix in (".md", ".rst", ".txt", ""):
            readme = path if readme is None or suffix == ".md" else readme
        if path.name == "SKILL.md":
            skills.append(_skill_report(path, root))
        in_tests = bool(TEST_PATH.search(rel))
        is_code = suffix in CODE_EXT
        agent_file = bool(AGENT_FILES.search(rel))
        if in_tests and is_code and not re.search(r"(?:^|/)(?:examples?|docs?)/", rel, re.I):
            tests += 1
        if not (is_code or agent_file or path.name in MANIFESTS or path == readme):
            continue
        try:
            if path.stat().st_size > MAX_FILE:
                oversized += 1
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if is_code:
            code_files += 1
            loc[CODE_EXT[suffix]] = loc.get(CODE_EXT[suffix], 0) + sum(1 for line in text.splitlines() if line.strip())
            if not in_tests:
                stubs += len(STUB.findall(text))
        rules = (RULES if is_code or path.name in MANIFESTS else []) + (AGENT_RULES + RULES if agent_file else [])
        folded = text.lower()
        for rule, level, pattern, meaning in rules:
            if rule in HINTS and not any(hint in folded for hint in HINTS[rule]):
                continue
            if rule == "dynamic-command" and not re.search(r"(?:^|/)(?:SKILL\.md$|commands/)", rel):
                continue  # Only skills and slash commands execute this syntax.
            match = pattern.search(text)
            if match:
                # Test data and docs describe attacks more often than they carry them out.
                shown = "low" if in_tests else level
                if shown == "high" and rule in ("prompt-override", "conceal-from-user") and _quoted(text, match):
                    shown = "medium"  # Skills often quote these phrases to warn against them.
                if shown == "high" and not skill and re.match(r"\.(?:agents|claude|cursor|codex)/", rel):
                    shown = "medium"  # The project's own developer tooling, not what users install.
                findings.append({"id": rule, "level": shown, "file": rel, "line": text.count("\n", 0, match.start()) + 1,
                                 "meaning": meaning, "code": _snippet(text, match).strip()[:140]})
        if agent_file and has_invisible(text):
            findings.append({"id": "invisible-text", "level": "medium", "file": rel, "line": 0, "code": "",
                             "meaning": "contains invisible characters that can hide instructions"})
        if path.name == "package.json" and "/" not in rel:
            findings += _npm_hooks(text, rel)
    unique, seen = [], set()
    for finding in sorted(findings, key=lambda f: ("high", "medium", "low").index(f["level"])):
        mark = (finding["id"], finding["file"])
        if mark not in seen:
            seen.add(mark)
            unique.append(finding)
    readme_text = readme.read_text(encoding="utf-8", errors="replace") if readme else ""
    total = sum(loc.values())
    return {
        "scope": base.relative_to(root).as_posix(), "files": files, "code_lines": total,
        "languages": dict(sorted(loc.items(), key=lambda kv: -kv[1])[:5]), "code_files": code_files, "test_files": tests,
        "workflows": workflows[:12], "manifests": manifests[:12], "lockfiles": lockfiles[:5],
        "license_file": any((root / n).is_file() for n in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING", "LICENCE", "UNLICENSE")),
        "security_policy": any((root / n).is_file() for n in ("SECURITY.md", ".github/SECURITY.md", "docs/SECURITY.md")),
        "readme_words": len(readme_text.split()),
        "readme_install": bool(re.search(r"(?im)^#+.*\b(?:install|getting started|quick ?start|setup|usage|deploy)", readme_text)),
        "stubs": stubs, "binaries": binaries[:8], "oversized_skipped": oversized,
        "skills": skills[:40], "findings": unique[:40],
        "finding_counts": {lvl: sum(f["level"] == lvl for f in unique) for lvl in ("high", "medium", "low")},
        "verdicts": _verdicts(total, tests, stubs, readme_text, skills, code_files),
    }


def _npm_hooks(text, rel):
    try:
        scripts = json.loads(text).get("scripts") or {}
    except (ValueError, AttributeError):
        return []
    out = []
    for hook in ("preinstall", "install", "postinstall"):
        command = str(scripts.get(hook, ""))
        if command:
            risky = re.search(r"curl|wget|https?://|base64|eval|node\s+-e|powershell", command, re.I)
            out.append({"id": "npm-" + hook, "level": "high" if risky else "medium", "file": rel, "line": 0,
                        "meaning": "runs automatically on npm install", "code": command[:140]})
    return out


def _verdicts(lines, tests, stubs, readme, skills, code_files):
    out = []
    words = len(readme.split())
    if lines < 50 and not skills:
        out.append("almost no source code (%d lines): a list, a template or a placeholder" % lines)
    elif words > 800 and lines < words / 4 and not skills:
        out.append("README is far larger than the code; check that the advertised features exist")
    if code_files and stubs >= 5 and stubs > lines / 400:
        out.append("%d stub or mock markers outside tests; features may be unfinished" % stubs)
    if lines > 1000 and tests == 0:
        out.append("no automated tests found")
    return out


def ci_status(client, ref, workflows):
    """Whether upstream's own CI passes, from public badge images. No API quota used."""
    states = {}
    names = sorted(workflows, key=lambda n: (not re.search(r"test|ci|build|check|main", n, re.I), n))[:4]
    for name in names:
        try:
            svg = client.get("%s/actions/workflows/%s/badge.svg" % (ref.url, name)).text
        except NetError:
            continue
        match = re.search(r"<title>[^<]*-\s*([a-z ]+)</title>", svg)
        if match and match.group(1) != "no status":
            states[name] = match.group(1).strip()
    return states


def readme_excerpt(root, limit=6000):
    for name in sorted(os.listdir(root)):
        if name.lower().startswith("readme") and (Path(root) / name).is_file():
            text = (Path(root) / name).read_text(encoding="utf-8", errors="replace")
            text = re.sub(r"(?s)<!--.*?-->", "", text)
            text = re.sub(r"!\[[^\]]*\]\([^)]*\)|<img[^>]*>|\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", "", text)
            return re.sub(r"\n{3,}", "\n\n", text).strip()[:limit]
    return ""
