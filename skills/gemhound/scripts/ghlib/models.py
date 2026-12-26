"""Repository identity and text helpers shared by every stage."""
import datetime as dt
import html
import re
import urllib.parse

GITHUB_RESERVED = {
    "about", "account", "apps", "collections", "contact", "customer-stories", "enterprise",
    "explore", "features", "issues", "join", "login", "marketplace", "new", "notifications",
    "orgs", "pricing", "pulls", "search", "security", "settings", "site", "solutions",
    "sponsors", "stars", "team", "topics", "trending", "users", "readme", "resources",
}
REPO_HOSTS = ("github.com", "gitlab.com", "codeberg.org")
_NAME = r"[A-Za-z0-9_.\-]+"
_URL_RE = re.compile(
    r"(?:https?://|git\+https://|git://|git@|ssh://git@|\b)(?:www\.)?(github\.com|gitlab\.com|codeberg\.org)"
    r"[/:](%s)/(%s(?:/%s)*)" % (_NAME, _NAME, _NAME), re.I)


class RepoRef:
    """A repository, or one skill inside it (`owner/repo//skill-name`)."""

    def __init__(self, host, path, skill=""):
        self.host, self.path, self.skill = host.lower(), path.strip("/"), skill

    @property
    def key(self):
        base = "%s/%s" % (self.host, self.path.lower())
        return base + ("//" + self.skill.lower() if self.skill else "")

    @property
    def short(self):
        base = self.path if self.host == "github.com" else "%s/%s" % (self.host, self.path)
        return base + ("//" + self.skill if self.skill else "")

    @property
    def url(self):
        return "https://%s/%s" % (self.host, self.path)

    @property
    def name(self):
        return self.path.rsplit("/", 1)[-1]

    def __eq__(self, other):
        return isinstance(other, RepoRef) and self.key == other.key

    def __hash__(self):
        return hash(self.key)


def _clean_name(name):
    name = name.rstrip(".,;:)'\"")
    return name[:-4] if name.lower().endswith(".git") else name


def parse_ref(text):
    """Parse `owner/repo`, `owner/repo//skill`, a repo URL or `hf:org/model`. None if invalid."""
    text = (text or "").strip()
    skill = ""
    match = re.match(r"^((?:https?://)?[^\s]+?)//([A-Za-z0-9_.\-]+)$", text)
    if match and not match.group(1).endswith(":"):
        text, skill = match.groups()
    if text.lower().startswith("hf:"):
        text = "https://huggingface.co/" + text[3:]
    match = re.match(r"^(?:https?://)?huggingface\.co/((?:spaces/|datasets/)?%s/%s)" % (_NAME, _NAME), text, re.I)
    if match:
        return RepoRef("huggingface.co", match.group(1))
    refs = extract_refs(text)
    if refs:
        refs[0].skill = skill
        return refs[0]
    match = re.match(r"^(%s)/(%s)$" % (_NAME, _NAME), text)
    if match and not set(match.group(1)) <= {"."} and not set(match.group(2)) <= {"."}:
        return RepoRef("github.com", "%s/%s" % (match.group(1), _clean_name(match.group(2))), skill)
    return None


def extract_refs(text):
    """All repository references in free text, in order, without duplicates."""
    found, seen = [], set()
    for host, owner, rest in _URL_RE.findall(html.unescape(text or "")):
        host = host.lower()
        if host == "gitlab.com":
            path = "%s/%s" % (owner, _clean_name(rest.split("/-/")[0]))
            if path.endswith("/-"):
                path = path[:-2]
        else:
            path = "%s/%s" % (owner, _clean_name(rest.split("/")[0]))
        name = path.rsplit("/", 1)[-1]
        if owner.lower() in GITHUB_RESERVED or not name or set(name) <= {"."} or set(owner) <= {"."}:
            continue
        ref = RepoRef(host, path)
        if ref.key not in seen:
            seen.add(ref.key)
            found.append(ref)
    return found


def strip_html(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


# Zero-width characters, bidi controls and Unicode tags can hide instructions.
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def clean(text, limit=160):
    """Make untrusted text safe to print on one line."""
    text = _CONTROL.sub(" ", _INVISIBLE.sub("", str(text or "")))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def has_invisible(text):
    """Hidden-text tricks: Unicode tags, bidi overrides or runs of zero-width characters.

    Single zero-width joiners are normal inside emoji and several scripts.
    """
    return bool(re.search("[\U000e0020-\U000e007e]{4,}|[\u202d\u202e\u2066-\u2068]|[\u200b\u200c\u2060-\u2064]{3,}", text))


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def parse_date(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(value, dt.timezone.utc)
    text = re.sub(r"\.\d+", "", str(value).strip()).replace("Z", "+00:00")
    text = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", text)
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = dt.datetime.fromisoformat(text[:10])
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def days_since(value):
    parsed = parse_date(value)
    return None if parsed is None else max(0, (utcnow() - parsed).days)


STOPWORDS = set(
    "a an and any are as at be best by can do find for from get good great has have help how i in into is it "
    "like me most my need of on open or our really repo repository repositories should some something source "
    "github that the their this to tool tools use using want what which with without would you your".split())


def stem(word):
    """Crude stemming, enough to match extract/extraction, table/tables and pdf/pdfs."""
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    for suffix in ("ation", "ion", "ing", "ie", "ed", "er"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    return word[:-1] if len(word) > 4 and word.endswith("e") else word


def terms(text):
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "").lower()
    return [stem(w) for w in re.findall(r"[a-z0-9][a-z0-9+#]*", text) if w not in STOPWORDS and len(w) > 1]


def quote(text):
    return urllib.parse.quote(text, safe="")
