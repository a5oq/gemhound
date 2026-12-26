"""Profile a local codebase so searches fit its stack. Reads files only; sends nothing."""
import json
import os
import re
from pathlib import Path

from .source import CODE_EXT, _walk

FRAMEWORKS = {
    "react": "React", "next": "Next.js", "vue": "Vue", "nuxt": "Nuxt", "svelte": "Svelte", "@angular/core": "Angular",
    "express": "Express", "fastify": "Fastify", "@nestjs/core": "NestJS", "electron": "Electron", "vite": "Vite",
    "tailwindcss": "Tailwind CSS", "prisma": "Prisma", "three": "three.js", "django": "Django", "flask": "Flask",
    "fastapi": "FastAPI", "torch": "PyTorch", "tensorflow": "TensorFlow", "pandas": "pandas", "langchain": "LangChain",
    "anthropic": "Anthropic SDK", "@anthropic-ai/sdk": "Anthropic SDK", "openai": "OpenAI SDK", "sqlalchemy": "SQLAlchemy",
    "actix-web": "Actix", "axum": "Axum", "tokio": "Tokio", "rails": "Rails", "laravel/framework": "Laravel"}
CHECKS = {
    "tests": r"(?:^|/)(?:tests?|__tests__|spec)/|\.(?:test|spec)\.|(?:^|/)test_",
    "ci": r"^\.github/workflows/|^\.gitlab-ci\.yml$|^\.circleci/|^azure-pipelines",
    "linter": r"(?:^|/)(?:\.eslintrc|eslint\.config|biome\.json|ruff\.toml|\.ruff\.toml|\.flake8|\.golangci|\.rubocop|clippy\.toml)",
    "formatter": r"(?:^|/)(?:\.prettierrc|prettier\.config|biome\.json|\.editorconfig|rustfmt\.toml)",
    "containers": r"(?:^|/)(?:Dockerfile|(?:docker-)?compose\.ya?ml)",
    "dependency updates": r"^(?:\.github/)?(?:dependabot\.ya?ml|renovate\.json)",
    "type checking": r"(?:^|/)(?:tsconfig\.json|mypy\.ini|pyrightconfig\.json|py\.typed)",
    "docs": r"^docs?/|^README",
    "agent setup": r"^(?:CLAUDE|AGENTS)\.md$|^\.claude/|^\.mcp\.json$"}


def _requirement(text):
    match = re.match(r"\s*([A-Za-z0-9][\w.\-]*)", text)
    return match.group(1).lower() if match else None


ARRAY = re.compile(r"""^([\w.\-"']+)\s*=\s*\[((?:[^\[\]"'#]|"[^"]*"|'[^']*'|\#[^\n]*)*)\]""", re.M)


def _python_deps(text):
    """Dependencies from the pyproject tables that hold them (extras contain brackets and quotes)."""
    deps = []
    for table in re.split(r"(?m)^(?=\[)", text):
        name = table.split("\n", 1)[0].strip().strip("[]")
        if name == "tool.poetry.dependencies" or re.match(r"tool\.poetry\.group\.[^.]+\.dependencies$", name):
            deps += [k.lower() for k in re.findall(r"(?m)^([\w.\-]+)\s*=", table) if k != "python"]
        elif name in ("project", "project.optional-dependencies", "dependency-groups"):
            for key, body in ARRAY.findall(table):
                if name != "project" or key == "dependencies":
                    deps += [_requirement(a or b) for a, b in re.findall(r"\"([^\"]+)\"|'([^']+)'", body)]
    return [d for d in deps if d]


def profile(root):
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError("not a directory: %s" % root)
    languages, deps, manifests, paths, engines = {}, {}, [], [], {}
    engine = "Unity" if (root / "ProjectSettings" / "ProjectVersion.txt").is_file() else \
        "Godot" if (root / "project.godot").is_file() else "Unreal" if list(root.glob("*.uproject")) else ""
    for path in _walk(root):
        rel = path.relative_to(root).as_posix()
        paths.append(rel)
        if path.suffix.lower() in CODE_EXT:
            name = CODE_EXT[path.suffix.lower()]
            languages[name] = languages.get(name, 0) + 1
        if path.name not in ("package.json", "pyproject.toml", "requirements.txt", "Cargo.toml", "go.mod", "Gemfile", "composer.json"):
            continue
        manifests.append(rel)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.name in ("package.json", "composer.json"):
                data = json.loads(text)
                sections = ("dependencies", "devDependencies", "peerDependencies", "require", "require-dev")
                names = [d for s in sections for d in (data.get(s) or {})]
                if isinstance(data.get("engines"), dict):
                    engines.update(data["engines"])
            elif path.name == "pyproject.toml":
                names = _python_deps(text)
                want = re.search(r"requires-python\s*=\s*[\"']([^\"']+)", text)
                engines.update({"python": want.group(1)} if want else {})
            elif path.name == "requirements.txt":
                names = [_requirement(line) for line in text.splitlines() if not re.match(r"\s*(?:#|-|$)", line)]
            elif path.name == "Cargo.toml":
                names = [n for block in re.findall(r"(?ms)^\[(?:dev-|build-)?dependencies\]\s*\n(.*?)(?=^\[|\Z)", text)
                         for n in re.findall(r"(?m)^([\w-]+)\s*=", block)]
            elif path.name == "go.mod":
                names = re.findall(r"(?m)^\s*(?:require\s+)?([\w.\-]+\.[\w.\-]+/\S+)\s+v", text)
            else:
                names = re.findall(r"(?m)^\s*gem\s+['\"]([^'\"]+)", text)
        except (OSError, ValueError, AttributeError, TypeError):
            continue
        for name in filter(None, names):
            deps[name] = deps.get(name, 0) + 1
    present = {name: any(re.search(p, rel, re.I) for rel in paths) for name, p in CHECKS.items()}
    if "pyproject.toml" in manifests:
        text = (root / "pyproject.toml").read_text(encoding="utf-8", errors="replace")
        present["linter"] |= "[tool.ruff" in text
        present["formatter"] |= bool(re.search(r"\[tool\.(?:black|ruff)", text))
        present["type checking"] |= bool(re.search(r"\[tool\.(?:mypy|pyright)", text))
    licence = next((p for p in paths if re.match(r"(?i)^(?:licen[cs]e|copying)", p)), None)
    return {
        "root": root.name, "files": len(paths), "engine": engine,
        "languages": dict(sorted(languages.items(), key=lambda kv: -kv[1])[:6]),
        "frameworks": sorted({FRAMEWORKS[d] for d in deps if d in FRAMEWORKS}), "runtimes": engines,
        "manifests": manifests[:12], "dependencies": sorted(deps)[:120], "licence_file": licence,
        "has": sorted(k for k, v in present.items() if v), "missing": sorted(k for k, v in present.items() if not v),
        "platform": os.name}
