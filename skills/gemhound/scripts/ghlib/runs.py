"""Run store: what was searched and which evidence was actually collected.

Verification statuses are computed from this ledger. A claim such as "tested"
is impossible unless the matching tool ran and recorded a result.
"""
import json
import os
import re
import uuid

from .models import utcnow


class Run:
    def __init__(self, path):
        self.path = path
        self.id = path.name

    # -- lifecycle
    @classmethod
    def create(cls, config, need):
        slug = "-".join(re.findall(r"[a-z0-9]+", need.lower())[:4])[:40] or "search"
        run_id = "%s-%s-%s" % (utcnow().strftime("%m%d"), slug, uuid.uuid4().hex[:4])
        path = config.cache_dir / "runs" / run_id
        path.mkdir(parents=True)
        run = cls(path)
        run.write("run.json", {"id": run_id, "need": need, "created": utcnow().isoformat(timespec="seconds"),
                               "searches": [], "candidates": {}, "threads": []})
        (config.cache_dir / "runs" / "latest").write_text(run_id, encoding="utf-8")
        return run

    @classmethod
    def open(cls, config, run_id=None):
        root = config.cache_dir / "runs"
        if not run_id:
            try:
                run_id = (root / "latest").read_text(encoding="utf-8").strip()
            except OSError:
                return None
        if not re.match(r"^[a-z0-9\-]+$", run_id) or not (root / run_id / "run.json").is_file():
            return None
        return cls(root / run_id)

    # -- storage
    def read(self, name, default=None):
        try:
            return json.loads((self.path / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

    def write(self, name, value):
        target = self.path / name
        tmp = target.with_name("%s.%d.tmp" % (target.name, os.getpid()))
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, target)

    # -- evidence ledger
    def record(self, ref, kind, data):
        entry = {"key": ref.key, "kind": kind, "at": utcnow().isoformat(timespec="seconds"), "data": data}
        with open(self.path / "evidence.jsonl", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def evidence(self, ref=None, kind=None):
        entries = []
        try:
            lines = (self.path / "evidence.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return entries
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if (ref is None or entry["key"] == ref.key) and (kind is None or entry["kind"] == kind):
                entries.append(entry)
        return entries

    def latest(self, ref, kind):
        found = self.evidence(ref, kind)
        return found[-1]["data"] if found else None
