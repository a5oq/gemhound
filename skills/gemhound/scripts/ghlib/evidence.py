"""Check that cited pages exist and really talk about the project."""
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from .models import clean, extract_refs, quote, strip_html
from .net import NetError, host_of

KINDS = ("review", "benchmark", "usage", "docs", "video")
YOUTUBE = ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be")


def _oembed(client, url):
    data = client.get("https://www.youtube.com/oembed?format=json&url=" + quote(url)).json()
    return "%s (by %s)" % (data.get("title", ""), data.get("author_name", ""))


def check_page(client, ref, url, homepage=""):
    """Fetch one page and report whether it names the project."""
    result = {"url": url, "domain": host_of(url).replace("www.", "")}
    try:
        if host_of(url) in YOUTUBE:
            text = result["title"] = _oembed(client, url)
        else:
            raw = client.get(url).text
            title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
            result["title"] = clean(strip_html(title.group(1)) if title else "", 140)
            text = raw
    except NetError as exc:
        # A site that blocks scripts is not proof of a dead link.
        result["state"] = "missing" if exc.status in (400, 404, 410) else "unreachable"
        result["detail"] = str(exc)
        return result
    names = [re.sub(r"[-_.]+", "[-_. ]?", re.escape(n).replace("\\-", "-").replace("\\.", ".").replace("\\_", "_"))
             for n in {ref.name, ref.skill} if n]
    site = host_of(homepage) if homepage else ""
    linked = any(found.host == ref.host and found.path.lower() == ref.path.lower() for found in extract_refs(text)) or \
        bool(site and site != "github.com" and site in text)
    pattern = r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(n for n in names if len(n) >= 4) if any(len(n) >= 4 for n in names) else None
    named = len(re.findall(pattern, strip_html(text), re.I)) if pattern else 0
    in_title = bool(pattern and re.search(pattern, result["title"], re.I))
    if not linked and not named:
        result["state"] = "not-mentioned"
    elif pattern and not in_title and named < 3 and host_of(url) != site:
        # An article about something else that names the project once is not evidence for it.
        result["state"], result["match"] = "brief-mention", "named %d time%s" % (named, "" if named == 1 else "s")
    else:
        result["state"], result["match"] = "confirmed", "links to the project" if linked else "mentions the name"
    return result


def is_independent(ref, page, homepage=""):
    """Pages run by the project itself do not count as independent evidence."""
    owner = ref.path.split("/")[0].lower()
    parts = urllib.parse.urlsplit(page["url"])
    if page["domain"] in (ref.host, "raw.githubusercontent.com"):
        return not parts.path.lower().strip("/").startswith(owner + "/") and parts.path.strip("/") != ""
    site = host_of(homepage).replace("www.", "") if homepage else ""
    return page["domain"] != "%s.github.io" % owner and not (site and page["domain"].endswith(site))


def check_links(client, urls):
    """{url: "ok" | "missing" | "unreachable"} for a list of URLs."""
    def one(url):
        try:
            if host_of(url) in YOUTUBE and re.search(r"v=|youtu\.be/|/shorts/", url):
                _oembed(client, url)
            else:
                client.get(url, retries=0)
            return "ok"
        except NetError as exc:
            return "missing" if exc.status in (400, 404, 410) else "unreachable"
    unique = list(dict.fromkeys(urls))
    with ThreadPoolExecutor(max_workers=10) as pool:
        return dict(zip(unique, pool.map(one, unique)))


def find_urls(text):
    urls = []
    for url in re.findall(r"https?://[^\s<>\"'`\])|]+", text):
        url = url.rstrip(".,;:!?*_")
        if re.search(r"//(?:localhost|127\.|0\.0\.0\.0|example\.)", url) or "{" in url:
            continue
        urls.append(url)
    return list(dict.fromkeys(urls))
