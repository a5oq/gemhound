"""Metadata verification: is it real, alive, licensed, used and free of known holes?

Works without a GitHub token by combining ecosyste.ms, deps.dev, OSV data,
registries and public GitHub feeds. Each fact keeps the source it came from.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote

from .models import clean, days_since, extract_refs, parse_ref, quote
from .net import NetError

PERMISSIVE = {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "0bsd", "unlicense", "cc0-1.0", "zlib",
              "mit-0", "bsl-1.0", "blueoak-1.0.0", "python-2.0", "postgresql", "ncsa", "wtfpl", "bsd-3-clause-clear"}
WEAK_COPYLEFT = {"mpl-2.0", "lgpl-2.1", "lgpl-3.0", "lgpl-2.0", "epl-1.0", "epl-2.0", "cddl-1.0", "eupl-1.2", "artistic-2.0"}
STRONG_COPYLEFT = {"gpl-2.0", "gpl-3.0"}
NETWORK_COPYLEFT = {"agpl-3.0", "osl-3.0"}
RESTRICTED = re.compile(r"busl|sspl|elastic|commons.?clause|polyform|fsl|functional.source|sustainable.use|"
                        r"cc-by-nc|non.?commercial|proprietary|prosperity|llama|gemma|rail", re.I)


def license_class(spdx):
    lic = re.sub(r"-(only|or-later)$", "", (spdx or "").strip().lower()).rstrip("+")
    if not lic or lic == "none":
        return "none"
    if lic in ("noassertion", "other", "see license in license"):
        return "custom"
    if RESTRICTED.search(lic):
        return "restricted"
    for name, group in (("permissive", PERMISSIVE), ("weak-copyleft", WEAK_COPYLEFT),
                        ("strong-copyleft", STRONG_COPYLEFT), ("network-copyleft", NETWORK_COPYLEFT)):
        if lic in group:
            return name
    return "custom"


def classify_license_text(text):
    """Identify a licence from its file when the platform could not. Returns an id or ''."""
    head = re.sub(r"\s+", " ", text[:6000]).lower()
    for needle, name in (
            ("business source license", "BUSL-1.1"), ("server side public license", "SSPL-1.0"),
            ("elastic license", "Elastic-2.0"), ("functional source license", "FSL-1.1"),
            ("sustainable use license", "Sustainable-Use-1.0"), ("polyform", "PolyForm"),
            ("commons clause", "Commons-Clause"), ("noncommercial", "CC-BY-NC"),
            ("affero general public license", "AGPL-3.0"), ("lesser general public license", "LGPL-3.0"),
            ("gnu general public license version 2", "GPL-2.0"), ("gnu general public license", "GPL-3.0"),
            ("mozilla public license", "MPL-2.0"), ("apache license", "Apache-2.0"),
            ("permission is hereby granted, free of charge", "MIT"),
            ("permission to use, copy, modify, and/or distribute", "ISC"),
            ("this is free and unencumbered software", "Unlicense"),
            ("neither the name of", "BSD-3-Clause"), ("redistribution and use in source and binary", "BSD-2-Clause")):
        if needle in head:
            return name
    return ""


def _try(notes, label, func, *args):
    try:
        return func(*args)
    except NetError as exc:
        if exc.status != 404:
            notes.append("%s: %s" % (label, exc))
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        notes.append("%s: unexpected response (%s)" % (label, type(exc).__name__))
    return None


# --- repository metadata --------------------------------------------------

def _from_github(client, ref):
    r = client.get("https://api.github.com/repos/" + ref.path).json()
    if r.get("private"):
        # Private names must not be sent on to third-party services.
        raise NetError("private repository; not looked up elsewhere", 403)
    return {"source": "api.github.com", "full_name": r["full_name"], "description": r.get("description"),
            "archived": r["archived"], "disabled": r.get("disabled"), "fork": r["fork"],
            "parent": (r.get("parent") or {}).get("full_name"), "license": (r.get("license") or {}).get("spdx_id"),
            "stars": r["stargazers_count"], "forks": r["forks_count"], "watchers": r.get("subscribers_count"),
            "open_issues": r["open_issues_count"], "created": r["created_at"], "pushed": r["pushed_at"],
            "size_kb": r["size"], "language": r.get("language"), "homepage": r.get("homepage"),
            "topics": r.get("topics") or []}


def _from_ecosystems(client, ref):
    r = client.get("https://repos.ecosyste.ms/api/v1/repositories/lookup?url=" + quote(ref.url)).json()
    return {"source": "ecosyste.ms (synced %s)" % (r.get("last_synced_at") or "?")[:10],
            "full_name": r["full_name"], "description": r.get("description"), "archived": bool(r.get("archived")),
            "fork": bool(r.get("fork")), "license": r.get("license"), "stars": r.get("stargazers_count"),
            "forks": r.get("forks_count"), "watchers": r.get("subscribers_count"),
            "open_issues": r.get("open_issues_count"), "created": r.get("created_at"), "pushed": r.get("pushed_at"),
            "size_kb": r.get("size"), "language": r.get("language"), "homepage": r.get("homepage"),
            "topics": r.get("topics") or [], "status": r.get("status"),
            "commits": (r.get("commit_stats") or {}).get("total_commits"),
            "committers": (r.get("commit_stats") or {}).get("total_committers")}


def _from_gitlab(client, ref):
    r = client.get("https://gitlab.com/api/v4/projects/%s?license=true" % quote(ref.path)).json()
    return {"source": "gitlab.com", "full_name": r["path_with_namespace"], "description": r.get("description"),
            "archived": bool(r.get("archived")), "fork": "forked_from_project" in r,
            "license": (r.get("license") or {}).get("key"), "stars": r.get("star_count"), "forks": r.get("forks_count"),
            "open_issues": r.get("open_issues_count"), "created": r.get("created_at"), "pushed": r.get("last_activity_at"),
            "topics": r.get("topics") or []}


def _from_codeberg(client, ref):
    r = client.get("https://codeberg.org/api/v1/repos/" + ref.path).json()
    return {"source": "codeberg.org", "full_name": r["full_name"], "description": r.get("description"),
            "archived": bool(r.get("archived")), "fork": bool(r.get("fork")), "license": (r.get("licenses") or [None])[0],
            "stars": r.get("stars_count"), "forks": r.get("forks_count"), "open_issues": r.get("open_issues_count"),
            "created": r.get("created_at"), "pushed": r.get("updated_at"), "size_kb": r.get("size"),
            "language": r.get("language"), "topics": r.get("topics") or []}


def _from_huggingface(client, ref):
    kind, _, name = ref.path.partition("/") if ref.path.startswith(("spaces/", "datasets/")) else ("models", "", ref.path)
    r = client.get("https://huggingface.co/api/%s/%s" % (kind, name)).json()
    files = [s.get("rfilename", "") for s in r.get("siblings") or []]
    lic = (r.get("cardData") or {}).get("license")
    return {"source": "huggingface.co", "full_name": r["id"], "description": r.get("pipeline_tag") or "",
            "archived": bool(r.get("disabled")), "fork": False, "license": lic if isinstance(lic, str) else None,
            "stars": r.get("likes"), "downloads": r.get("downloads"), "created": r.get("createdAt"),
            "pushed": r.get("lastModified"), "gated": r.get("gated") or False, "topics": (r.get("tags") or [])[:15],
            "safetensors": any(f.endswith(".safetensors") for f in files),
            "pickle_files": [f for f in files if f.endswith((".bin", ".pt", ".pth", ".pkl", ".ckpt"))][:5]}


def lookup(client, ref):
    """Best available metadata as (facts or None, notes). Falls back across sources."""
    notes = []
    sources = {"gitlab.com": [_from_gitlab], "codeberg.org": [_from_codeberg], "huggingface.co": [_from_huggingface]}.get(ref.host)
    if sources is None:
        # Keep a few unauthenticated calls in reserve for the user's other tools.
        sources = [_from_github, _from_ecosystems] if client.github_budget("core", 5) else [_from_ecosystems]
    missing = False
    for source in sources:
        try:
            return source(client, ref), notes
        except NetError as exc:
            if exc.status in (404, 410, 451):
                missing = True
                if source is _from_github:
                    break  # GitHub itself is authoritative about absence.
            else:
                notes.append(str(exc))
                if "private repository" in str(exc):
                    break
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            notes.append("unexpected response (%s)" % type(exc).__name__)
    if missing:
        notes.append("not found")
    return None, notes


# --- further signals ------------------------------------------------------

def _feed(client, ref):
    """Live last commit and rename detection, straight from GitHub's public feed."""
    response = client.get("%s/commits.atom" % ref.url)
    stamps = re.findall(r"<updated>([^<]+)</updated>", response.text)
    moved = parse_ref(response.url.replace("/commits.atom", ""))
    return {"last_commit": stamps[1] if len(stamps) > 1 else (stamps or [None])[0],
            "moved_to": moved.path if moved and moved.key != ref.key and not ref.skill else None}


def _releases(client, ref):
    entries = re.findall(r"<entry>(.*?)</entry>", client.get("%s/releases.atom" % ref.url).text, re.S)
    parsed = []
    for entry in entries:
        when = re.search(r"<updated>([^<]+)", entry)
        tag = re.search(r'/releases/tag/([^"]+)"', entry)
        parsed.append({"tag": unquote(tag.group(1)) if tag else "?", "date": when.group(1)[:10] if when else None})
    recent = sum(1 for p in parsed if (days_since(p["date"]) or 9999) <= 365)
    return {"latest": parsed[0] if parsed else None, "past_year": recent, "recent": parsed}


def _issues(client, ref):
    d = client.get("https://issues.ecosyste.ms/api/v1/hosts/GitHub/repositories/" + quote(ref.path)).json()
    keep = ("past_year_issues_count", "past_year_issues_closed_count", "past_year_pull_requests_count",
            "past_year_merged_pull_requests_count", "past_year_issue_authors_count", "last_synced_at")
    return {k: d.get(k) for k in keep}


def _scorecard(client, ref):
    card = client.get("https://api.deps.dev/v3/projects/" + quote("github.com/" + ref.path)).json().get("scorecard")
    if not card:
        return None
    weak = [c["name"] for c in card.get("checks", []) if 0 <= c.get("score", -1) <= 3]
    return {"score": card.get("overallScore"), "date": (card.get("date") or "")[:10], "weak_checks": weak,
            "dangerous_workflow": any(c["name"] == "Dangerous-Workflow" and c.get("score") == 0 for c in card.get("checks", []))}


def _awesome(client, ref):
    lists = client.get("https://awesome.ecosyste.ms/api/v1/projects/%s/lists" % quote("github.com/" + ref.path.lower())).json()
    return len(lists)


def _hn(client, ref):
    data = client.get("https://hn.algolia.com/api/v1/search?query=%s&restrictSearchableAttributes=url&tags=story&hitsPerPage=20"
                      % quote("%s/%s" % (ref.host, ref.path))).json()
    hits = [h for h in data.get("hits", []) if ref in extract_refs(h.get("url") or "")]
    if not hits:
        return None
    best = max(hits, key=lambda h: h.get("points") or 0)
    return {"stories": len(hits), "points": best.get("points") or 0, "comments": best.get("num_comments") or 0,
            "url": "https://news.ycombinator.com/item?id=" + best["objectID"]}


def readme_notice(text, name):
    """What maintainers say about the project's state at the top of the README.

    Metadata misses this: a project can look active while its own README says it is
    finished, frozen or not meant for production. Returns (level, sentence) or None.
    """
    head = re.sub(r"(?s)<!--.*?-->|<[^>]+>", " ", text[:6000])
    head = re.sub(r"\[?!\[[^\]]*\]\([^)]*\)(?:\]\([^)]*\))?", " ", head)[:3000]
    subject = r"(?:\b(?:this|the)\s+(?:\w+\s+){0,2}(?:project|repo(?:sitory)?|package|library|app(?:lication)?|plugin|module|tool)|\b%s)" % re.escape(name)
    state = r"[^.\n]{0,30}\b(?:is|has been|are)\s+(?:now\s+|fully\s+|officially\s+|being\s+|currently\s+)*"
    ended = r"(?:deprecated|unmaintained|abandoned|discontinued|archived|(?:no longer|not)\s+(?:being\s+)?(?:actively\s+)?(?:maintained|developed|supported))"
    for level, pattern in (
            ("stop", r"(?m)^[#>*_\s]*(?:\[?!?\w*\]?\s*)?(?:deprecated|unmaintained|no longer maintained|discontinued)\b[!.:*_ ]*$"),
            ("stop", subject + state + ended),
            ("warn", r"\bmaintenance mode\b|\blooking for (?:a |new |additional )*maintainers?\b|\bnon-production use\b|"
                     r"\bnot (?:yet )?(?:ready|suitable|recommended|intended|meant) for (?:use in )?production\b")):
        match = re.search(pattern, head, re.I)
        if match:
            start = max(head.rfind("\n", 0, match.start()), head.rfind(". ", 0, match.start())) + 1
            ends = [e for e in (head.find("\n", match.end()), head.find(". ", match.end())) if e != -1]
            return [level, clean(head[start: min(ends) if ends else None].strip(" #>*_"), 220)]
    return None


def _notice(client, ref):
    for path in ("README.md", "readme.md", "README.rst"):
        try:
            return readme_notice(_raw(client, ref, path), ref.name)
        except NetError as exc:
            if exc.status != 404:
                raise
    return None


# --- packages -------------------------------------------------------------

def _raw(client, ref, path):
    return client.get("https://raw.githubusercontent.com/%s/HEAD/%s" % (ref.path, path)).text


def _toml_name(text, tables):
    current = ""
    for line in text.splitlines():
        table = re.match(r"\s*\[([^\[\]]+)\]", line)
        if table:
            current = table.group(1).strip()
        name = re.match(r"\s*name\s*=\s*[\"']([^\"']+)[\"']", line)
        if name and current in tables:
            return name.group(1)
    return None


def package_names(client, ref):
    """(ecosystem, name) pairs declared by manifests at the repository root."""
    found = []
    for path in ("package.json", "pyproject.toml", "Cargo.toml"):
        try:
            text = _raw(client, ref, path)
        except NetError:
            continue
        if path == "package.json":
            try:
                manifest = json.loads(text)
            except ValueError:
                continue
            if manifest.get("name") and not manifest.get("private"):
                found.append(("npm", manifest["name"]))
        elif path == "pyproject.toml":
            name = _toml_name(text, ("project", "tool.poetry"))
            if name:
                found.append(("pypi", name))
        else:
            name = _toml_name(text, ("package",))
            if name:
                found.append(("cargo", name))
    if not found:
        found = _published_names(client, ref)
    return found


def _published_names(client, ref):
    """Monorepos: ask deps.dev which published packages point at this repository."""
    try:
        data = client.get("https://api.deps.dev/v3/projects/%s:packageversions" % quote("github.com/" + ref.path)).json()
    except NetError:
        return []
    plain = re.sub(r"[^a-z0-9]", "", ref.name.lower())
    seen = {}
    for v in data.get("versions", []):
        name = (v["versionKey"]["system"].lower(), v["versionKey"]["name"])
        short = re.sub(r"[^a-z0-9]", "", name[1].lower().split("/")[-1])
        if name[0] not in ("npm", "pypi", "cargo") or short not in (plain, plain.replace("js", ""), "core", "cli"):
            continue
        rank = seen.setdefault(name, [False, not name[1].startswith("@"), 0])
        rank[0] = rank[0] or "ATTESTATION" in (v.get("relationProvenance") or "")
        rank[2] += 1
    # Anyone can publish a package that claims this repository as its source. Prefer signed
    # build records, then the plain name; a scoped repackage by a stranger comes last.
    ordered = sorted(seen, key=lambda n: ([not seen[n][0], not seen[n][1], -seen[n][2]], n))
    attested = [n for n in ordered if seen[n][0]]
    return attested[:2] or ordered[:1]


def package_facts(client, ref, eco, name):
    """Registry facts, including whether the package links back to this repository."""
    fact = {"ecosystem": eco, "name": name}
    if eco == "npm":
        d = client.get("https://registry.npmjs.org/%s/latest" % quote(name).replace("%40", "@")).json()
        repo = d.get("repository")
        link = repo.get("url", "") if isinstance(repo, dict) else str(repo or "")
        # npm accepts the shorthand "owner/repo" or "github:owner/repo".
        link = re.sub(r"^github:", "", link)
        scripts = d.get("scripts") or {}
        fact.update(version=d.get("version"), license=d.get("license") if isinstance(d.get("license"), str) else None,
                    deprecated=bool(d.get("deprecated")), dependencies=len(d.get("dependencies") or {}),
                    install_scripts=[k for k in ("preinstall", "install", "postinstall") if k in scripts],
                    engines=(d.get("engines") or {}).get("node") if isinstance(d.get("engines"), dict) else None)
        link_text = link + " " + str(d.get("homepage") or "")
        try:
            fact["downloads_month"] = client.get(
                "https://api.npmjs.org/downloads/point/last-month/" + name).json().get("downloads")
        except NetError:
            pass
    elif eco == "pypi":
        info = client.get("https://pypi.org/pypi/%s/json" % quote(name)).json()["info"]
        link_text = " ".join([str(info.get("home_page") or "")] + [str(u) for u in (info.get("project_urls") or {}).values()])
        lic = info.get("license_expression") or info.get("license") or ""
        fact.update(version=info.get("version"), license=lic if len(lic) < 40 else None,
                    deprecated=any("Inactive" in c for c in info.get("classifiers") or []) or bool(info.get("yanked")),
                    dependencies=len([r for r in info.get("requires_dist") or [] if "extra ==" not in r]),
                    requires_python=info.get("requires_python"))
        try:
            fact["downloads_month"] = client.get(
                "https://pypistats.org/api/packages/%s/recent" % quote(name.lower())).json()["data"]["last_month"]
        except (NetError, KeyError, TypeError):
            pass
    else:
        crate = client.get("https://crates.io/api/v1/crates/" + quote(name)).json()["crate"]
        link_text = "%s %s" % (crate.get("repository"), crate.get("homepage"))
        fact.update(version=crate.get("max_stable_version") or crate.get("newest_version"), deprecated=False,
                    downloads_month=round((crate.get("recent_downloads") or 0) / 3))
    direct = parse_ref(link_text.split()[0]) if link_text.split() else None
    linked = {r.key for r in extract_refs(link_text)} | ({direct.key} if direct else set())
    # A package whose metadata points elsewhere may be a name-squatter.
    fact["links_back"] = (ref.host + "/" + ref.path.lower()) in linked if linked else None
    if fact.get("version"):
        fact["advisories"], fact["malware"] = _advisories(client, eco, name, fact["version"])
    return fact


def _advisories(client, eco, name, version):
    """(ordinary advisory ids or None if unknown, malware records) for one release."""
    body = json.dumps({"package": {"name": name, "ecosystem": {"npm": "npm", "pypi": "PyPI", "cargo": "crates.io"}[eco]},
                       "version": version}).encode()
    try:
        vulns = client.get("https://api.osv.dev/v1/query", data=body, headers={"Content-Type": "application/json"}).json()
    except NetError:
        return None, []
    ordinary, malware = [], []
    for vuln in vulns.get("vulns", []):
        if not vuln["id"].startswith("MAL-"):
            ordinary.append(vuln["id"])
            continue
        # Malware records often claim an open-ended range but list the exact hijacked
        # releases. The list is what matters; without one, assume the worst.
        listed = [v for a in vuln.get("affected") or [] if (a.get("package") or {}).get("name", name).lower() == name.lower()
                  for v in a.get("versions") or []]
        malware.append({"id": vuln["id"], "versions": listed, "current": not listed or version in listed})
    return ordinary, malware


# --- assembly -------------------------------------------------------------

def verify(client, ref):
    """Collect all facts for one repository, with flags."""
    notes = []
    facts = {"key": ref.key, "ref": ref.short, "url": ref.url}
    meta, why = lookup(client, ref)
    notes += why
    if meta is None:
        facts.update(exists=False if "not found" in why else None, notes=notes, flags=[])
        facts["flags"] = flags(facts)
        return facts
    facts.update(meta, exists=True, description=clean(meta.get("description"), 300))
    if ref.host == "github.com":
        tasks = {"feed": _feed, "releases": _releases, "issues": _issues, "scorecard": _scorecard,
                 "awesome_lists": _awesome, "hacker_news": _hn, "notice": _notice, "packages": package_names}
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {name: pool.submit(_try, notes, name, func, client, ref) for name, func in tasks.items()}
            got = {name: future.result() for name, future in futures.items()}
        facts.update(got.pop("feed") or {})
        names = got.pop("packages") or []
        facts.update({k: v for k, v in got.items() if v is not None})
        facts["packages"] = [p for p in (_try(notes, "package " + n, package_facts, client, ref, e, n)
                                         for e, n in names) if p]
    # A repository with clients in several languages tags them all. Show the one users install.
    releases = facts.get("releases") or {}
    version = next((p["version"] for p in facts.get("packages") or [] if p.get("version")), None)
    match = next((r for r in releases.pop("recent", []) if version and re.search(r"(?:^|[^\d.])%s$" % re.escape(version), r["tag"])), None)
    if match:
        releases["latest"] = match
    facts["license_class"] = license_class(facts.get("license"))
    if facts["license_class"] == "custom" and ref.host == "github.com":
        for path in ("LICENSE", "LICENSE.md", "LICENSE.txt"):
            text = _try([], "license", _raw, client, ref, path)
            if text:
                title = next((line.strip(" #*=") for line in text.splitlines() if line.strip(" #*=-")), "")
                facts["license_title"] = clean(title, 60)
                facts["license_detected"] = classify_license_text(text)
                if facts["license_detected"]:
                    facts["license_class"] = license_class(facts["license_detected"])
                    if facts["license_class"] == "custom":
                        facts["license_class"] = "restricted"
                break
    facts["notes"] = notes
    facts["flags"] = flags(facts)
    return facts


def license_name(f):
    """Readable licence name, using the licence file's own title when no standard id fits."""
    if f.get("license_detected"):
        return f["license_detected"]
    if f.get("license_class") == "custom" and f.get("license_title"):
        return "non-standard: \"%s\"" % f["license_title"]
    return f.get("license") or "none found"


def flags(f):
    """Plain-language warnings. Each is (level, code, text); level is stop, warn or info."""
    out = []

    def add(level, code, text):
        out.append([level, code, text])

    if f.get("exists") is False:
        add("stop", "NOT_FOUND", "repository does not exist or is not public")
        return out
    if f.get("exists") is None:
        add("warn", "UNCHECKED", "no source could be reached; nothing about this repository is confirmed")
        return out
    if f.get("archived") or f.get("disabled"):
        add("stop", "ARCHIVED", "archived or disabled by its owner; no fixes will come")
    level, words = f.get("notice") or (None, "")
    if level == "stop":
        add("stop", "DEPRECATED", 'the README says: "%s"' % words)
    elif level:
        add("warn", "MAINTAINER_NOTICE", 'the README says: "%s"' % words)
    if f.get("moved_to"):
        add("info", "MOVED", "now lives at " + f["moved_to"])
    age = days_since(f.get("last_commit") or f.get("pushed"))
    if age is not None and age > 1095:
        add("stop", "ABANDONED", "no commits for %.1f years" % (age / 365))
    elif age is not None and age > 365:
        add("warn", "STALE", "no commits for %d months" % (age // 30))
    kind = f.get("license_class")
    if kind == "none":
        add("warn", "NO_LICENSE", "no licence found; by default you have no right to reuse the code")
    elif kind == "restricted":
        add("warn", "NOT_OPEN_SOURCE", "%s restricts use; not an open-source licence"
            % (f.get("license_detected") or f.get("license")))
    elif kind == "custom":
        add("warn", "CUSTOM_LICENSE", "licence is %s; read it before use" % license_name(f))
    elif kind == "network-copyleft":
        add("info", "AGPL", "network copyleft: offering a modified version as a service requires sharing source")
    elif kind == "strong-copyleft":
        add("info", "GPL", "copyleft: distributed derivative works must use the same licence")
    for p in f.get("packages") or []:
        label = "%s:%s" % (p["ecosystem"], p["name"])
        if p.get("deprecated"):
            add("stop", "DEPRECATED", label + " is marked deprecated, inactive or yanked in its registry")
        for found in p.get("malware") or []:
            if found["current"]:
                add("stop", "MALWARE", "%s %s is on record as malicious (https://osv.dev/vulnerability/%s)"
                    % (label, p.get("version"), found["id"]))
            else:
                add("warn", "PAST_MALWARE", "%s was hijacked before: %s was malicious (https://osv.dev/vulnerability/%s); pin a known good version"
                    % (label, ", ".join(found["versions"][:4]), found["id"]))
        if p.get("advisories"):
            add("warn", "VULNERABLE", "%s %s has known advisories: %s"
                % (label, p.get("version"), ", ".join(p["advisories"][:4])))
        if p.get("links_back") is False:
            add("warn", "PACKAGE_MISMATCH", label + " links to a different repository; confirm it before installing")
        if p.get("install_scripts"):
            add("info", "INSTALL_SCRIPT", "%s runs %s on install" % (label, ", ".join(p["install_scripts"])))
    stars, forks, watchers = f.get("stars") or 0, f.get("forks"), f.get("watchers")
    if stars >= 1000 and forks is not None and forks < stars * 0.012 and (watchers or 0) < stars * 0.003:
        add("warn", "STAR_ANOMALY", "%d stars but only %d forks and %s watchers; popularity may be inflated"
            % (stars, forks, watchers if watchers is not None else "?"))
    born = days_since(f.get("created"))
    if born is not None and born < 90:
        add("info", "YOUNG", "created %d days ago; little track record" % born)
    if f.get("fork"):
        add("info", "FORK", "fork of %s; compare with the original" % (f.get("parent") or "another repository"))
    card = f.get("scorecard") or {}
    if card.get("dangerous_workflow"):
        add("warn", "DANGEROUS_WORKFLOW", "OpenSSF Scorecard found an exploitable CI workflow pattern")
    if f.get("pickle_files") and not f.get("safetensors"):
        add("warn", "PICKLE_WEIGHTS", "weights ship only as pickle files, which can run code when loaded")
    if f.get("gated"):
        add("info", "GATED", "access must be requested on Hugging Face")
    year = f.get("issues") or {}
    opened, closed = year.get("past_year_issues_count") or 0, year.get("past_year_issues_closed_count") or 0
    if opened >= 20 and closed < opened * 0.2:
        add("warn", "ISSUES_IGNORED", "%d issues opened in the past year, %d closed" % (opened, closed))
    return out
