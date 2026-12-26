"""Shared helpers. Tests never touch the network or the user's cache."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "gemhound"
sys.path.insert(0, str(SKILL / "scripts"))
sys.dont_write_bytecode = True

from ghlib.config import Config  # noqa: E402
from ghlib.models import parse_ref  # noqa: E402
from ghlib.net import NetError, Response  # noqa: E402
from ghlib.runs import Run  # noqa: E402


class FakeClient:
    """Answers from a {url fragment: payload} map. A payload may be a dict, text or a NetError."""

    def __init__(self, routes, config=None):
        self.routes, self.config, self.seen, self.waited = routes, config, [], 0

    def get(self, url, headers=None, data=None, **_):
        self.seen.append((url, headers, data))
        for fragment, payload in self.routes.items():
            if fragment in url:
                if isinstance(payload, Exception):
                    raise payload
                final = url
                if isinstance(payload, tuple):
                    final, payload = payload
                body = payload if isinstance(payload, str) else json.dumps(payload)
                return Response(final, 200, body.encode(), {})
        raise NetError("no route for " + url, 404)

    def github_budget(self, *_):
        return True


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._env = dict(os.environ)
        for name in ("GITHUB_TOKEN", "GH_TOKEN", "YOUTUBE_API_KEY", "HTTPS_PROXY", "https_proxy"):
            os.environ.pop(name, None)
        os.environ["GEMHOUND_CACHE_DIR"] = str(self.tmp / "cache")
        os.environ["GEMHOUND_CONFIG"] = str(self.tmp / "config.json")
        self.config = Config()
        self.addCleanup(self._restore)

    def _restore(self):
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()

    def tree(self, files, name="repo"):
        root = self.tmp / name
        for path, text in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return root


def facts(**changes):
    base = {"exists": True, "license": "MIT", "license_class": "permissive", "last_commit": "2999-01-01T00:00:00Z",
            "releases": {"latest": {"tag": "v1", "date": "2999-01-01"}, "past_year": 5}, "issues": {}, "packages": [],
            "stars": 500, "forks": 50, "description": "A tool", "flags": [], "notes": []}
    base.update(changes)
    return base


def source_facts(**changes):
    base = {"findings": [], "skills": [], "code_lines": 2000, "code_files": 20, "test_files": 5, "workflows": ["ci.yml"],
            "lockfiles": ["uv.lock"], "readme_words": 400, "readme_install": True, "manifests": ["Dockerfile"], "verdicts": [],
            "security_policy": True, "ci": {"ci.yml": "passing"}, "commit": "abc"}
    base.update(changes)
    return base


__all__ = ["Case", "FakeClient", "NetError", "ROOT", "SKILL", "Run", "facts", "parse_ref", "source_facts"]
