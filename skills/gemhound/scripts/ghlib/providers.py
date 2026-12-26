"""Search providers. Each takes (client, query, limit) and returns hit dicts.

Add a provider by writing a function and registering it in PROVIDERS. Hits use:
  ref          RepoRef or None        title, description, url
  stars, downloads, updated, license, topics, language (all optional)
  thread       {title, url, points, comments, date} for community discussions
"""
import datetime as dt
import os
import re
import urllib.parse

from .models import RepoRef, extract_refs, parse_ref, quote, strip_html
from .net import NetError


def _hit(ref, title, url, description="", **extra):
    hit = {"ref": ref, "title": title or "", "url": url or "", "description": strip_html(description)[:400]}
    hit.update({k: v for k, v in extra.items() if v not in (None, "", [])})
    return hit


def _params(**kwargs):
    return urllib.parse.urlencode(kwargs)


# --- code hosts -----------------------------------------------------------

def _github_items(client, q, limit, sort=""):
    if not client.github_budget("search"):
        raise NetError("GitHub search quota used up for this minute (set GITHUB_TOKEN for more)", 429)
    params = {"q": q + " is:public", "per_page": min(limit, 100)}
    if sort:
        params["sort"] = sort
    url = "https://api.github.com/search/repositories?" + _params(**params)
    try:
        data = client.get(url).json()
    except NetError as exc:
        # The quota refills every minute. Waiting beats answering without the main source.
        if exc.status not in (403, 429) or not client.github_budget("search"):
            raise
        data = client.get(url).json()
    hits = []
    for item in data.get("items", []):
        if item.get("private"):  # A token may see private repositories. Never surface them.
            continue
        lic = item.get("license") or {}
        hits.append(_hit(
            RepoRef("github.com", item["full_name"]), item["full_name"], item["html_url"],
            item.get("description"), stars=item.get("stargazers_count"), updated=item.get("pushed_at"),
            license=lic.get("spdx_id"), topics=item.get("topics"), language=item.get("language"),
            archived=item.get("archived") or None, fork=item.get("fork") or None))
    return hits


def github(client, query, limit):
    """Best-match search. GitHub ANDs every word, so empty results retry inside READMEs."""
    hits = _github_items(client, query, limit)
    if len(hits) < 3 and len(query.split()) > 1:
        seen = {h["ref"] for h in hits}
        hits += [h for h in _github_items(client, query + " in:name,description,topics,readme", limit)
                 if h["ref"] not in seen]
    return hits


def github_gems(client, query, limit):
    """Small, recently active projects that star-sorted searches bury."""
    since = (dt.date.today() - dt.timedelta(days=270)).isoformat()
    return _github_items(client, "%s stars:15..%d pushed:>%s archived:false"
                         % (query, client.config["gem_max_stars"], since), limit)


def github_topics(client, query, limit):
    """Repositories filed under the matching topic, via ecosyste.ms (no key needed)."""
    slug = "-".join(re.findall(r"[a-z0-9]+", query.lower()))
    data = client.get("https://repos.ecosyste.ms/api/v1/topics/%s?%s" % (
        quote(slug), _params(per_page=min(limit, 50), sort="stargazers_count", order="desc"))).json()
    return [_hit(parse_ref(r.get("html_url") or r["full_name"]), r["full_name"], r.get("html_url"),
                 r.get("description"), stars=r.get("stargazers_count"), updated=r.get("pushed_at"),
                 license=r.get("license"), topics=r.get("topics"), language=r.get("language"),
                 archived=r.get("archived") or None, fork=r.get("fork") or None)
            for r in data.get("repositories", [])]


def gitlab(client, query, limit):
    data = client.get("https://gitlab.com/api/v4/projects?" + _params(
        search=query, order_by="star_count", sort="desc", per_page=min(limit, 50), visibility="public")).json()
    return [_hit(RepoRef("gitlab.com", p["path_with_namespace"]), p["path_with_namespace"], p["web_url"],
                 p.get("description"), stars=p.get("star_count"), updated=p.get("last_activity_at"),
                 topics=p.get("topics"))
            for p in data if (p.get("star_count") or 0) >= 2]


def codeberg(client, query, limit):
    data = client.get("https://codeberg.org/api/v1/repos/search?" + _params(
        q=query, sort="stars", order="desc", limit=min(limit, 50))).json()
    return [_hit(RepoRef("codeberg.org", r["full_name"]), r["full_name"], r["html_url"], r.get("description"),
                 stars=r.get("stars_count"), updated=r.get("updated_at"), language=r.get("language"),
                 topics=r.get("topics"), archived=r.get("archived") or None)
            for r in data.get("data", []) if not r.get("private")]


# --- package registries ---------------------------------------------------

def npm(client, query, limit):
    data = client.get("https://registry.npmjs.org/-/v1/search?" + _params(text=query, size=min(limit, 50))).json()
    hits = []
    for obj in data.get("objects", []):
        pkg = obj["package"]
        links = pkg.get("links") or {}
        hits.append(_hit(parse_ref(links.get("repository", "")), pkg["name"], links.get("npm"),
                         pkg.get("description"), package="npm:" + pkg["name"], updated=pkg.get("date"),
                         downloads=(obj.get("downloads") or {}).get("monthly"), license=pkg.get("license"),
                         topics=pkg.get("keywords")))
    return hits


def crates(client, query, limit):
    data = client.get("https://crates.io/api/v1/crates?" + _params(q=query, per_page=min(limit, 50))).json()
    return [_hit(parse_ref(c.get("repository") or ""), c["name"], "https://crates.io/crates/" + c["name"],
                 c.get("description"), package="cargo:" + c["name"], updated=c.get("updated_at"),
                 downloads=c.get("recent_downloads")) for c in data.get("crates", [])]


def rubygems(client, query, limit):
    data = client.get("https://rubygems.org/api/v1/search.json?" + _params(query=query)).json()
    return [_hit(parse_ref(g.get("source_code_uri") or g.get("homepage_uri") or ""), g["name"],
                 g.get("project_uri"), g.get("info"), package="gem:" + g["name"],
                 updated=g.get("version_created_at"), license=(g.get("licenses") or [None])[0])
            for g in data[:limit]]


def packagist(client, query, limit):
    data = client.get("https://packagist.org/search.json?" + _params(q=query, per_page=min(limit, 50))).json()
    return [_hit(parse_ref(p.get("repository") or ""), p["name"], p.get("url"), p.get("description"),
                 package="composer:" + p["name"], downloads=p.get("downloads"))
            for p in data.get("results", [])]


def nuget(client, query, limit):
    data = client.get("https://azuresearch-usnc.nuget.org/query?" + _params(q=query, take=min(limit, 50))).json()
    return [_hit(parse_ref(p.get("projectUrl") or ""), p["id"], "https://www.nuget.org/packages/" + p["id"],
                 p.get("description"), package="nuget:" + p["id"], topics=p.get("tags"))
            for p in data.get("data", [])]


# --- AI ecosystems --------------------------------------------------------

def skills_sh(client, query, limit):
    """skills.sh directory, through the same public endpoint as the `npx skills` CLI."""
    data = client.get("https://skills.sh/api/search?" + _params(q=query, limit=min(limit, 50))).json()
    hits = []
    for s in data.get("skills", []):
        ref = parse_ref(s.get("source", ""))
        if ref:
            ref.skill = s.get("skillId") or s.get("name") or ""
        hits.append(_hit(ref, s.get("name"), "https://skills.sh/" + s.get("id", ""),
                         "Agent skill from " + s.get("source", ""), installs=s.get("installs")))
    return hits


def mcp_registry(client, query, limit):
    """Official MCP registry. Its search matches one substring of the server name."""
    words = sorted((w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in ("mcp", "server", "servers")),
                   key=len, reverse=True)
    if not words:
        return []
    data = client.get("https://registry.modelcontextprotocol.io/v0.1/servers?" + _params(
        search=words[0], version="latest", limit=min(limit * 2, 100))).json()
    hits = []
    for entry in data.get("servers", []):
        server = entry.get("server", {})
        repo = server.get("repository") or {}
        packages = [p.get("identifier") for p in server.get("packages") or [] if p.get("identifier")]
        remotes = [r.get("url") for r in server.get("remotes") or [] if r.get("url")]
        hits.append(_hit(parse_ref(repo.get("url", "")), server.get("name"),
                         repo.get("url") or server.get("websiteUrl") or (remotes or [""])[0],
                         server.get("description"), package=(packages or [None])[0],
                         remote=(remotes or [None])[0]))
    # Servers with published source can be verified, so they come first.
    return sorted(hits, key=lambda h: h["ref"] is None)[:limit]


def _huggingface(client, query, limit, kind):
    data = client.get("https://huggingface.co/api/%s?%s" % (kind, _params(
        search=query, limit=min(limit, 50), sort="downloads" if kind == "models" else "likes", direction=-1))).json()
    prefix = "" if kind == "models" else kind + "/"
    hits = []
    for m in data:
        lic = next((t.split(":", 1)[1] for t in m.get("tags", []) if t.startswith("license:")), None)
        hits.append(_hit(RepoRef("huggingface.co", prefix + m["id"]), m["id"], "https://huggingface.co/" + prefix + m["id"],
                         " ".join(filter(None, [m.get("pipeline_tag"), m.get("library_name")])),
                         stars=m.get("likes"), downloads=m.get("downloads"), license=lic,
                         updated=m.get("lastModified"), topics=m.get("tags")))
    return hits


def hf_models(client, query, limit):
    return _huggingface(client, query, limit, "models")


def hf_spaces(client, query, limit):
    return _huggingface(client, query, limit, "spaces")


# --- community ------------------------------------------------------------

def _mentions(refs, thread, text, cap=6):
    # A post linking dozens of repositories is a list, not a recommendation.
    return [_hit(ref, ref.short, ref.url, "", thread=thread, mention=True) for ref in refs[:cap]] or \
        [_hit(None, thread["title"], thread["url"], text, thread=thread, mention=True)]


def hacker_news(client, query, limit):
    data = client.get("https://hn.algolia.com/api/v1/search?" + _params(
        query=query, tags="story", hitsPerPage=min(limit, 50))).json()
    hits = []
    for h in data.get("hits", []):
        thread = {"title": h.get("title") or "", "url": "https://news.ycombinator.com/item?id=" + h["objectID"],
                  "points": h.get("points") or 0, "comments": h.get("num_comments") or 0,
                  "date": (h.get("created_at") or "")[:10], "site": "Hacker News"}
        refs = extract_refs((h.get("url") or "") + " " + (h.get("story_text") or ""))
        hits += _mentions(refs, thread, h.get("story_text") or "")
    return hits


def hn_comments(client, query, limit):
    """Repositories people recommend inside comments: a strong source of overlooked projects."""
    data = client.get("https://hn.algolia.com/api/v1/search?" + _params(
        query=query + " github.com", tags="comment", hitsPerPage=min(limit * 2, 60))).json()
    hits = []
    for h in data.get("hits", []):
        refs = extract_refs(h.get("comment_text") or "")
        if refs:
            thread = {"title": h.get("story_title") or "comment", "points": 0, "comments": 0, "site": "Hacker News",
                      "url": "https://news.ycombinator.com/item?id=" + h["objectID"],
                      "date": (h.get("created_at") or "")[:10]}
            hits += _mentions(refs, thread, "")
    return hits


def stackexchange(client, query, limit):
    hits = []
    for site in ("softwarerecs", "stackoverflow"):
        data = client.get("https://api.stackexchange.com/2.3/search/advanced?" + _params(
            q=query, site=site, pagesize=min(limit, 20), order="desc", sort="votes", filter="withbody")).json()
        for q in data.get("items", []):
            thread = {"title": strip_html(q.get("title")), "url": q.get("link"), "points": q.get("score") or 0,
                      "comments": q.get("answer_count") or 0, "site": "Stack Exchange",
                      "date": dt.datetime.fromtimestamp(q.get("creation_date", 0), dt.timezone.utc).date().isoformat()}
            hits += _mentions(extract_refs(q.get("body") or ""), thread, "")
    return hits


def reddit_archive(client, query, limit):
    """Reddit posts through the third-party PullPush archive. Slow, and months behind."""
    data = client.get("https://api.pullpush.io/reddit/search/submission/?" + _params(
        q=query, size=min(limit, 50), sort="desc", sort_type="score"), timeout=25, retries=0).json()
    hits = []
    for p in data.get("data", []):
        if p.get("over_18") or str(p.get("subreddit", "")).startswith("u_"):
            continue
        thread = {"title": p.get("title") or "", "url": "https://www.reddit.com" + (p.get("permalink") or ""),
                  "points": p.get("score") or 0, "comments": p.get("num_comments") or 0,
                  "site": "Reddit r/%s" % p.get("subreddit"),
                  "date": dt.datetime.fromtimestamp(float(p.get("created_utc") or 0), dt.timezone.utc).date().isoformat()}
        hits += _mentions(extract_refs("%s %s" % (p.get("url") or "", p.get("selftext") or "")), thread, "")
    return hits


def youtube(client, query, limit):
    """YouTube Data API. Only runs when YOUTUBE_API_KEY is set."""
    data = client.get("https://www.googleapis.com/youtube/v3/search?" + _params(
        part="snippet", type="video", q=query, maxResults=min(limit, 25)),
        headers={"X-Goog-Api-Key": os.environ["YOUTUBE_API_KEY"]}).json()
    hits = []
    for item in data.get("items", []):
        snippet = item["snippet"]
        thread = {"title": strip_html(snippet.get("title")), "points": 0, "comments": 0, "site": "YouTube",
                  "url": "https://www.youtube.com/watch?v=" + item["id"]["videoId"],
                  "date": (snippet.get("publishedAt") or "")[:10]}
        hits += _mentions(extract_refs(snippet.get("description") or ""), thread, "")
    return hits


# name: (function, weight in rank fusion, modes, kinds or None for all, languages or None, env var needed)
ALL, SLOW = ("quick", "deep", "extreme"), ("deep", "extreme")
CODE = ("any", "repo", "app", "library", "agent", "template", "plugin", "skill", "mcp")
PROVIDERS = {
    "github": (github, 1.0, ALL, CODE, None, None),
    "github_gems": (github_gems, 0.6, ALL, CODE, None, None),
    "github_topics": (github_topics, 0.8, ALL, CODE, None, None),
    "gitlab": (gitlab, 0.5, SLOW, CODE, None, None),
    "codeberg": (codeberg, 0.5, SLOW, CODE, None, None),
    "npm": (npm, 0.7, ALL, ("library", "plugin", "mcp"), ("javascript", "typescript"), None),
    "crates": (crates, 0.7, ALL, ("library", "plugin"), ("rust",), None),
    "rubygems": (rubygems, 0.7, ALL, ("library", "plugin"), ("ruby",), None),
    "packagist": (packagist, 0.7, ALL, ("library", "plugin"), ("php",), None),
    "nuget": (nuget, 0.7, ALL, ("library", "plugin"), ("c#", "csharp", "dotnet"), None),
    "skills_sh": (skills_sh, 1.0, ALL, ("skill",), None, None),
    "mcp_registry": (mcp_registry, 0.8, ALL, ("mcp",), None, None),
    "hf_models": (hf_models, 1.0, ALL, ("model",), None, None),
    "hf_spaces": (hf_spaces, 0.6, SLOW, ("model",), None, None),
    "hacker_news": (hacker_news, 0.6, ALL, None, None, None),
    "hn_comments": (hn_comments, 0.7, ALL, None, None, None),
    "stackexchange": (stackexchange, 0.5, SLOW, CODE, None, None),
    "reddit_archive": (reddit_archive, 0.6, SLOW, None, None, None),
    "youtube": (youtube, 0.5, SLOW, None, None, "YOUTUBE_API_KEY"),
}
KINDS = ("any", "repo", "app", "library", "skill", "mcp", "model", "agent", "template", "plugin")


def select(mode, kind, language, disabled=(), only=None):
    """Names of the providers that apply to a request."""
    chosen = []
    for name, (_, _, modes, kinds, languages, env) in PROVIDERS.items():
        if name in disabled or (env and not os.environ.get(env)):
            continue
        if only:
            if name in only:
                chosen.append(name)
            continue
        if mode not in modes or (kinds and kind not in kinds):
            continue
        if languages and language and language.lower() not in languages:
            continue
        chosen.append(name)
    return chosen

