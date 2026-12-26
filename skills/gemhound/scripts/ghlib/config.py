"""Configuration: defaults < user config file < environment variables.

Config is never read from the current project. A cloned, untrusted repository
must not be able to redirect cache paths or change safety limits.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

DEFAULTS = {
    "cache_dir": "",
    "cache_ttl_hours": 12,
    "http_timeout": 15,
    "max_clone_mb": 400,
    "gem_max_stars": 1500,
    "disabled_providers": [],
    "use_gh_cli_token": False,
    "sandbox_memory": "2g",
    "sandbox_cpus": "2",
    "sandbox_timeout": 600,
}

# Research budgets per mode. "verify" and "inspect" are targets for the agent.
MODES = {
    "quick": {"queries": 3, "per_query": 15, "top": 15, "verify": 6, "inspect": 2},
    "deep": {"queries": 6, "per_query": 25, "top": 25, "verify": 12, "inspect": 5},
    "extreme": {"queries": 12, "per_query": 40, "top": 40, "verify": 20, "inspect": 8},
}


def config_path():
    override = os.environ.get("GEMHOUND_CONFIG")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "gemhound" / "config.json"


class Config:
    def __init__(self, overrides=None):
        self.values = dict(DEFAULTS)
        self.warnings = []
        path = config_path()
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("top level must be an object")
                for key, value in loaded.items():
                    if key not in DEFAULTS:
                        self.warnings.append("unknown config key ignored: %s" % key)
                    elif type(value) is not type(DEFAULTS[key]):
                        self.warnings.append("config key %s has the wrong type; default used" % key)
                    else:
                        self.values[key] = value
            except (OSError, ValueError) as exc:
                self.warnings.append("config file ignored (%s): %s" % (path, exc))
        if os.environ.get("GEMHOUND_CACHE_DIR"):
            self.values["cache_dir"] = os.environ["GEMHOUND_CACHE_DIR"]
        self.values.update(overrides or {})
        self._token = None

    def __getitem__(self, key):
        return self.values[key]

    @property
    def cache_dir(self):
        configured = self.values["cache_dir"]
        if configured:
            return Path(configured).expanduser()
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        return Path(base) / "gemhound"

    @property
    def github_token(self):
        if self._token is None:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
            # The gh CLI login is only borrowed when the user opted in.
            if not token and self.values["use_gh_cli_token"] and shutil.which("gh"):
                try:
                    token = subprocess.run(
                        ["gh", "auth", "token"], capture_output=True, text=True, timeout=10
                    ).stdout.strip()
                except (OSError, subprocess.SubprocessError):
                    token = ""
            self._token = token.strip()
        return self._token
