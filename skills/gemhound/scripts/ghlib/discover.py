"""Discovery: fan out over providers, merge by repository, order without star bias."""
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout

from .models import clean, days_since, extract_refs, parse_ref, stem, terms
from .net import NetError
from .providers import PROVIDERS, select

RRF_K = 20
# Each provider contributes at most this many calls per discovery, to respect free quotas.
CALL_CAPS = {"github": 6, "github_gems": 3, "stackexchange": 3, "reddit_archive": 2, "hn_comments": 6, "youtube": 2}
DEADLINE = 90
ENRICH = 24
GENERIC_TOPICS = set(
    "hacktoberfest awesome open-source opensource python javascript typescript nodejs node react vue go golang rust java "
    "php docker docker-compose kubernetes linux windows macos web webapp app api rest-api cli css html github framework "
    "library tool tools developer-tools productivity collaboration ai llm self-hosted selfhosted mit".split())


def _call_caps(client):
    caps = dict(CALL_CAPS)
    if not client.config.github_token:
        # Without a token GitHub allows ten searches a minute; an empty result costs a retry.
        caps.update(github=4, github_gems=2)
    return caps


def run_search(client, queries, mode, kind, language, per_query, only=None):
    names = select(mode, kind, language, client.config["disabled_providers"], only)
    caps = _call_caps(client)
    jobs, status = [], {}
    for name in names:
        use = queries[: caps.get(name, len(queries))]
        status[name] = {"calls": len(use), "hits": 0, "errors": []}
        jobs += [(name, q) for q in use]
    results = []
    started = time.monotonic()
    pool = ThreadPoolExecutor(max_workers=16)
    futures = {pool.submit(_provider_call, client, name, q, language, per_query): (name, q) for name, q in jobs}
    try:
        for future in as_completed(futures, timeout=DEADLINE):
            name, query = futures[future]
            try:
                hits = future.result()
                status[name]["hits"] += len(hits)
                results.append((name, query, hits))
            except NetError as exc:
                status[name]["errors"].append(str(exc))
            except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
                status[name]["errors"].append("unexpected response shape (%s)" % type(exc).__name__)
    except (TimeoutError, FuturesTimeout):  # Separate classes before Python 3.11.
        pass
    for future, (name, _) in futures.items():
        if not future.done():
            future.cancel()
            status[name]["errors"].append("skipped: %ds search deadline" % DEADLINE)
    pool.shutdown(wait=False)
    return results, status, round(time.monotonic() - started, 1)


def _provider_call(client, name, query, language, limit):
    if language and name in ("github", "github_gems"):
        query = '%s language:"%s"' % (query, language)
    return PROVIDERS[name][0](client, query, limit)


def merge(results, existing=None):
    """Combine hits into {key: candidate} and a list of community threads."""
    pool = dict(existing or {})
    threads = {}
    for provider, query, hits in results:
        weight = PROVIDERS[provider][1] if provider in PROVIDERS else 0.7
        seen_here = set()
        for rank, hit in enumerate(hits):
            thread = hit.get("thread")
            if thread and thread.get("url"):
                threads.setdefault(thread["url"], dict(thread, query=query))
            ref = hit.get("ref")
            if ref is None:
                if hit.get("mention") or not hit.get("url"):
                    continue
                key = hit["url"]
            else:
                key = ref.key
            if key in seen_here:
                continue
            seen_here.add(key)
            cand = pool.setdefault(key, {
                "key": key, "ref": ref.short if ref else "", "title": hit["title"], "url": ref.url if ref else hit["url"],
                "description": "", "sources": {}, "fused": 0.0, "threads": []})
            cand["fused"] += weight / (RRF_K + rank)
            cand["sources"][provider] = min(rank + 1, cand["sources"].get(provider, 999))
            if len(hit.get("description", "")) > len(cand["description"]):
                cand["description"] = hit["description"]
            for field in ("stars", "downloads", "installs", "updated", "license", "language", "package",
                          "archived", "fork", "remote", "topics"):
                if field in hit and field not in cand:
                    cand[field] = hit[field]
            if thread and len(cand["threads"]) < 4:
                cand["threads"].append(thread["url"])
    return pool, sorted(threads.values(), key=lambda t: -(t["points"] + t["comments"]))


def enrich(client, pool):
    """Describe repositories known only from a mention, so they can compete on content."""
    from .verify import _from_ecosystems
    bare = [c for c in pool.values() if c["ref"] and not c["description"] and "stars" not in c
            and c["key"].startswith(("github.com/", "gitlab.com/")) and "//" not in c["key"]]
    bare.sort(key=lambda c: -c["fused"])

    def fill(cand):
        try:
            meta = _from_ecosystems(client, parse_ref(cand["url"]))
        except (NetError, KeyError, TypeError, ValueError):
            return
        cand["now"] = parse_ref("https://%s/%s" % (cand["key"].split("/")[0], meta.get("full_name") or ""))
        cand["description"] = meta.get("description") or ""
        for field, value in (("stars", meta["stars"]), ("updated", meta["pushed"]), ("license", meta["license"]),
                             ("language", meta["language"]), ("topics", meta["topics"]), ("archived", meta["archived"]),
                             ("fork", meta["fork"])):
            if value:
                cand[field] = value
    with ThreadPoolExecutor(max_workers=8) as workers:
        list(workers.map(fill, bare[:ENRICH]))
    for cand in bare[:ENRICH]:
        now = cand.pop("now", None)
        if not now or now.key == cand["key"]:
            continue
        # Old links outlive renames. Fold the old name into the current one.
        del pool[cand["key"]]
        twin = pool.get(now.key)
        if twin is None:
            pool[now.key] = dict(cand, key=now.key, ref=now.short, title=now.short, url=now.url)
        else:
            twin["fused"] += cand["fused"]
            for name, rank in cand["sources"].items():
                twin["sources"][name] = min(rank, twin["sources"].get(name, 999))


def relevant_threads(threads, queries):
    """Discussions whose title covers at least half of one query (and two words of a longer one)."""
    wanted = [set(terms(q)) for q in queries if terms(q)]
    out = []
    for thread in threads:
        words = set(terms(thread["title"]))
        if any(len(w & words) >= max(min(2, len(w)), len(w) / 2) for w in wanted):
            out.append(thread)
    return out


LIST_RE = re.compile(r"\b(?:curated|collection|awesome|list) (?:list )?of\b|\bcurated list\b", re.I)


def lexical(pool, queries):
    """How well a candidate's own words cover each query, from 0 to 1.

    Coverage is measured per query and blended (best query and average), so a
    project that nails the core term is not punished for skipping a synonym.
    """
    wanted = [set(terms(q)) for q in queries]
    wanted = [w for w in wanted if w]
    out = {}
    for key, cand in pool.items():
        text = "%s %s %s %s" % (cand["ref"] or cand["title"], cand["title"], cand["description"],
                                " ".join(map(str, cand.get("topics") or [])))
        words = set(terms(text))
        joined = "".join(re.findall(r"[a-z0-9]+", text.lower()))
        cover = [sum(1.0 for t in w if t in words or (len(t) > 4 and t in joined)) / len(w) for w in wanted]
        out[key] = 0.5 * max(cover) + 0.5 * sum(cover) / len(cover) if cover else 0.0
    return out


def order(pool, queries, gem_max_stars, kind="any", language=None):
    """Rank by cross-source agreement and wording. Stars are shown but never scored."""
    if not pool:
        return []
    match = lexical(pool, queries)
    top = max(c["fused"] for c in pool.values()) or 1.0
    for key, cand in pool.items():
        cand["match"] = round(match[key], 2)
        score = 0.5 * math.sqrt(cand["fused"] / top) + 0.5 * match[key]
        if cand.get("archived"):
            score *= 0.4
        if cand.get("fork"):
            score *= 0.7
        if (cand.get("stars") or 0) < 10 and not cand.get("downloads") and not cand.get("installs") and len(cand["sources"]) < 3:
            score *= 0.8  # No sign yet that anyone uses it. Beyond this, popularity is not scored.
        if not cand["ref"]:
            score *= 0.6  # No public source to check.
        words = set(terms("%s %s %s" % (cand["ref"], cand["description"], " ".join(map(str, cand.get("topics") or [])))))
        if kind in ("skill", "mcp") and not words & KIND_WORDS[kind] and "//" not in key and "mcp_registry" not in cand["sources"]:
            score *= 0.5
        if language and cand.get("language") and cand["language"].lower() != language.lower():
            score *= 0.5
        if cand["title"].lower().split("/")[-1].startswith("awesome") or LIST_RE.search(cand["description"]):
            cand["is_list"] = True
            score *= 0.6
        cand["score"] = round(score, 3)
        stars, age = cand.get("stars"), days_since(cand.get("updated"))
        cand["gem"] = bool(stars is not None and 5 <= stars <= gem_max_stars and match[key] >= 0.45
                           and (age is None or age < 365) and not cand.get("archived") and not cand.get("is_list"))
    return sorted(pool.values(), key=lambda c: (-c["score"], c["key"]))


TALK = ("hacker_news", "hn_comments", "reddit_archive", "stackexchange")
KIND_WORDS = {"skill": {stem(w) for w in ("skill", "skills", "claude", "plugin")}, "mcp": {"mcp"}}


def shortlist(ordered, count):
    """Pick candidates in three lanes: best match, proven projects, small active ones.

    Pure text matching lets week-old repositories crowd out mature ones, and pure
    popularity does the reverse, so neither gets to fill the whole list.
    """
    big, small = max(1, count // 3), max(1, count // 4)
    chosen = {c["key"] for c in ordered[: count - big - small]}
    # People naming a well-known project in a matching discussion vouch for its relevance,
    # even when its own description ("infrastructure for everyone") says nothing useful.
    proven = sorted((c for c in ordered if (c["match"] >= 0.4 or min(c["sources"].get(s, 99) for s in TALK) <= 5) and not c.get("archived") and not c.get("is_list")
                     and (c.get("stars") or c.get("downloads") or c.get("installs"))),
                    key=lambda c: -c["score"] * math.log10(10 + max(c.get("stars") or 0, (c.get("downloads") or 0) / 100,
                                                                   (c.get("installs") or 0) / 10)))
    gems = sorted((c for c in ordered if c["gem"]), key=lambda c: -(c["score"] + 0.1 * len(c["sources"])))
    for source, lane in ((proven, big), (gems, small), (ordered, count)):
        room = min(lane, count - len(chosen))
        chosen |= {c["key"] for c in [c for c in source if c["key"] not in chosen][:room]}
    return [c for c in ordered if c["key"] in chosen][:count]


def queries_like(client, ref):
    """Search queries derived from an existing repository, for "something better than X"."""
    from .verify import lookup
    meta, _ = lookup(client, ref)
    if not meta:
        return [], None
    about = set(terms(meta.get("description") or ""))
    topics = [t.replace("-", " ") for t in meta.get("topics") or [] if t not in GENERIC_TOPICS and t != ref.name.lower()]
    # Topics the project also uses to describe itself say more than its tech stack does.
    core = [t for t in topics if set(terms(t)) & about]
    core += [t for t in topics if t not in core]
    queries = []
    if core:
        queries.append(core[0])
    if len(core) > 1:
        queries.append("%s %s" % (core[0], core[1]))
    queries.append("%s alternative" % ref.name)
    if not core:
        words = [w.strip(".,:;!()") for w in clean(meta.get("description"), 300).lower().split() if terms(w)]
        queries.insert(0, " ".join(words[:3]))
    return list(dict.fromkeys(q for q in queries if q.strip())), meta


def mine(client, url, match):
    """Repository links on a page, such as an awesome list or a comparison article."""
    ref = parse_ref(url)
    target = url
    if ref and ref.host == "github.com" and url.rstrip("/").lower().endswith(ref.path.lower()):
        target = "https://raw.githubusercontent.com/%s/HEAD/README.md" % ref.path
    text = client.get(target).text
    wanted = set(terms(match or ""))
    hits, seen = [], set()
    for line in text.splitlines():
        for found in extract_refs(line)[:8]:
            if found.key in seen or (ref and found.key == ref.key):
                continue
            overlap = len(wanted & set(terms(clean(line, 2000))))
            if wanted and not overlap:
                continue
            seen.add(found.key)
            hits.append((overlap, {"ref": found, "title": found.short, "url": found.url,
                                   "description": clean(re.sub(r"<[^>]+>|https?://[^\s)]+|[\[\]()*|`]", " ", line), 200)}))
    hits.sort(key=lambda pair: -pair[0])
    return [hit for _, hit in hits]
