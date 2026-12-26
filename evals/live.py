#!/usr/bin/env python3
"""Live evaluation against the real services. Not part of the unit tests, because results change over time.

    python evals/live.py detection            are dead, invented and restricted projects caught, and healthy ones left alone?
    python evals/live.py discovery            does one quick search shortlist the projects an expert would expect?
    python evals/live.py discovery-heldout    the same, on requests never used for tuning

Expected answers were written down before the first run. Without GITHUB_TOKEN the
discovery parts take several minutes, because GitHub allows ten searches a minute.
"""
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "gemhound" / "scripts"))
sys.dont_write_bytecode = True

from ghlib import discover, verify  # noqa: E402
from ghlib.config import MODES, Config  # noqa: E402
from ghlib.models import parse_ref  # noqa: E402
from ghlib.net import Client, NetError  # noqa: E402

HERE = Path(__file__).resolve().parent


def current_key(client, name):
    """The project's key today: a renamed repository is still the expected project."""
    ref = parse_ref(name)
    try:
        moved = parse_ref(client.get("https://repos.ecosyste.ms/api/v1/hosts/GitHub/repositories/" + ref.path).json()["full_name"]) if ref.host == "github.com" else ref
    except (NetError, KeyError, TypeError):
        moved = ref
    return {ref.key, moved.key}


def discovery(client, config, name):
    found = total = 0
    for case in json.loads((HERE / (name + ".json")).read_text(encoding="utf-8")):
        started = time.monotonic()
        client.waited = 0
        results, status, _ = discover.run_search(client, case["queries"], "quick", case["kind"], case.get("language"), MODES["quick"]["per_query"])
        pool, _ = discover.merge(results)
        discover.enrich(client, pool)
        ordered = discover.order(pool, [case["need"]] + case["queries"], config["gem_max_stars"], case["kind"], case.get("language"))
        keys = [c["key"].split("//")[0] for c in discover.shortlist(ordered, MODES["quick"]["top"])]
        everywhere = {c["key"].split("//")[0] for c in ordered}
        aliases = {e: current_key(client, e) for e in case["expect"]}
        hit = [e for e in case["expect"] if aliases[e] & set(keys)]
        pooled = [e for e in case["expect"] if aliases[e] & everywhere and e not in hit]
        missed = [e for e in case["expect"] if e not in hit and e not in pooled]
        found, total = found + len(hit), total + len(case["expect"])
        errors = ["%s: %s" % (n, s["errors"][0]) for n, s in status.items() if s["errors"]]
        print("%s\n  shortlisted %d/%d %s%s%s | %d candidates, %.1fs (+%ds quota wait)%s" % (
            case["need"], len(hit), len(case["expect"]), hit, " | found but not shortlisted %s" % pooled if pooled else "",
            " | not found %s" % missed if missed else "", len(pool), time.monotonic() - started - client.waited, client.waited,
            " | errors " + "; ".join(errors) if errors else ""), flush=True)
    print("TOTAL shortlisted %d of %d expected (%.0f%%)" % (found, total, 100 * found / total))


def detection(client, config, name):
    cases = json.loads((HERE / (name + ".json")).read_text(encoding="utf-8"))
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=5) as pool:
        facts = list(pool.map(lambda c: verify.verify(client, parse_ref(c["repo"])), cases))
    right = 0
    for case, fact in zip(cases, facts):
        codes = {code for level, code, _ in fact["flags"] if level in ("stop", "warn") or code in ("MOVED", "AGPL", "GPL")}
        good = set(case["flags"]) <= codes if case["flags"] else not any(level == "stop" for level, _, _ in fact["flags"])
        right += good
        print("%s %-34s expected %-28s got %s" % ("ok  " if good else "MISS", case["repo"], ",".join(case["flags"]) or "no STOP flag", ",".join(sorted(codes)) or "-"))
    print("TOTAL %d of %d correct in %.1fs" % (right, len(cases), time.monotonic() - started))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parts = {"discovery": discovery, "discovery-heldout": discovery, "detection": detection}
    if len(sys.argv) != 2 or sys.argv[1] not in parts:
        sys.exit(__doc__)
    settings = Config()
    parts[sys.argv[1]](Client(settings), settings, sys.argv[1])
