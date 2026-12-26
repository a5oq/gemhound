"""HTTP client: public hosts only, cached, size-capped, credential-safe."""
import gzip
import hashlib
import ipaddress
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import __version__

USER_AGENT = "gemhound/%s (open-source discovery skill)" % __version__
MAX_BYTES = 12 * 1024 * 1024


class NetError(Exception):
    """A request failed. `status` is the HTTP status, or 0 for transport errors."""

    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class Response:
    def __init__(self, url, status, body, headers, cached=False):
        self.url, self.status, self.body = url, status, body
        self.headers, self.cached = headers, cached

    @property
    def text(self):
        return self.body.decode("utf-8", "replace")

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8", "replace"))
        except ValueError:
            raise NetError("invalid JSON from %s" % host_of(self.url), self.status)


def host_of(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def _resolve(host):
    return {info[4][0] for info in socket.getaddrinfo(host, None)}


def assert_public(url):
    """Refuse non-HTTP(S) URLs and hosts that resolve to private addresses.

    Links come from untrusted pages, so a listing must not be able to point the
    client at cloud metadata services or machines on the local network.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise NetError("refused non-HTTP URL: %s" % url[:120])
    if parts.username or parts.password:
        raise NetError("refused URL with embedded credentials")
    if os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"):
        # Behind a proxy the local resolver may know nothing about the host.
        try:
            literal = ipaddress.ip_address(parts.hostname)
        except ValueError:
            return
        if not literal.is_global:
            raise NetError("refused non-public address: %s" % parts.hostname)
        return
    try:
        addresses = _resolve(parts.hostname)
    except (OSError, UnicodeError):
        raise NetError("cannot resolve host: %s" % parts.hostname)
    for address in addresses:
        if not ipaddress.ip_address(address.split("%")[0]).is_global:
            raise NetError("refused non-public address: %s" % parts.hostname)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_public(newurl)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and host_of(newurl) != host_of(req.full_url):
            # urllib forwards every header on redirect; never leak a token.
            for name in list(new.headers):
                if name.lower() in ("authorization", "cookie", "x-goog-api-key"):
                    del new.headers[name]
        return new


class Client:
    # Simultaneous requests per host. Free services stay free when used politely.
    HOST_LIMITS = {"api.github.com": 3, "hn.algolia.com": 3, "api.stackexchange.com": 1}
    DEFAULT_HOST_LIMIT = 4

    def __init__(self, config, offline=False):
        self.config = config
        self.offline = offline
        self.opener = urllib.request.build_opener(_SafeRedirect())
        self.cache = config.cache_dir / "http"
        self._locks = {}
        self._guard = threading.Lock()
        self._quota = threading.Lock()
        self.github_remaining = {}
        self.github_reset = {}
        self.max_wait = 62  # Seconds a search may wait for GitHub's per-minute quota to refill.
        self.requests = 0
        self.waited = 0

    def _host_lock(self, host):
        with self._guard:
            if host not in self._locks:
                limit = self.HOST_LIMITS.get(host, self.DEFAULT_HOST_LIMIT)
                self._locks[host] = threading.Semaphore(limit)
            return self._locks[host]

    def _cache_file(self, method, url, data):
        digest = hashlib.sha256(b"\0".join([method.encode(), url.encode(), data or b""])).hexdigest()
        return self.cache / digest[:2] / digest

    def _read_cache(self, path, ttl):
        try:
            if time.time() - path.stat().st_mtime > ttl:
                return None
            head, _, body = path.read_bytes().partition(b"\n")
            meta = json.loads(head)
            return Response(meta["url"], meta["status"], body, meta["headers"], cached=True)
        except (OSError, ValueError, KeyError):
            return None

    def _write_cache(self, path, response):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            meta = {"url": response.url, "status": response.status, "headers": response.headers}
            tmp = path.with_name("%s.%d.%d.tmp" % (path.name, os.getpid(), threading.get_ident()))
            tmp.write_bytes(json.dumps(meta).encode() + b"\n" + response.body)
            os.replace(tmp, path)
        except OSError:
            pass  # The cache is an optimisation; a read-only disk is not an error.

    def get(self, url, headers=None, data=None, timeout=None, ttl=None, retries=1):
        method = "POST" if data is not None else "GET"
        ttl = self.config["cache_ttl_hours"] * 3600 if ttl is None else ttl
        path = self._cache_file(method, url, data)
        cached = self._read_cache(path, ttl)
        if cached:
            return cached
        if self.offline:
            raise NetError("offline and not cached: %s" % host_of(url))
        assert_public(url)
        host = host_of(url)
        send = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip", "Accept": "*/*"}
        send.update(headers or {})
        if host == "api.github.com":
            send["Accept"] = "application/vnd.github+json"
            if self.config.github_token:
                send["Authorization"] = "Bearer " + self.config.github_token
        attempt = 0
        while True:
            request = urllib.request.Request(url, data=data, headers=send, method=method)
            try:
                with self._host_lock(host):
                    self.requests += 1
                    with self.opener.open(request, timeout=timeout or self.config["http_timeout"]) as raw:
                        body = raw.read(MAX_BYTES + 1)
                        if len(body) > MAX_BYTES:
                            raise NetError("response too large from %s" % host)
                        if (raw.headers.get("Content-Encoding") or "").lower() == "gzip":
                            body = _gunzip(body)
                        kept = {
                            k.lower(): v for k, v in raw.headers.items()
                            if k.lower().startswith("x-ratelimit") or k.lower() == "content-type"
                        }
                        response = Response(raw.geturl(), raw.status, body, kept)
                self._note_rate(host, kept)
                if ttl > 0:
                    self._write_cache(path, response)
                return response
            except urllib.error.HTTPError as exc:
                self._note_rate(host, {k.lower(): v for k, v in exc.headers.items()})
                status = exc.code
                exc.close()
                if status in (500, 502, 503, 504) and attempt < retries:
                    attempt += 1
                    time.sleep(0.6 * attempt)
                    continue
                raise NetError(_explain(host, status), status)
            except NetError:
                raise
            except (urllib.error.URLError, OSError, EOFError, ValueError) as exc:
                reason = getattr(exc, "reason", exc)
                if isinstance(reason, NetError):
                    raise reason
                if attempt < retries and not isinstance(reason, socket.timeout):
                    attempt += 1
                    time.sleep(0.4 * attempt)
                    continue
                raise NetError("%s: %s" % (host, reason))

    def _note_rate(self, host, headers):
        if host != "api.github.com" or "x-ratelimit-remaining" not in headers:
            return
        try:
            bucket = headers.get("x-ratelimit-resource", "core")
            self.github_remaining[bucket] = int(headers["x-ratelimit-remaining"])
            self.github_reset[bucket] = int(headers.get("x-ratelimit-reset") or 0)
        except ValueError:
            pass

    def github_budget(self, bucket, floor=0):
        """True while the known remaining quota for `bucket` is above `floor`."""
        remaining = self.github_remaining.get(bucket)
        if remaining is None or remaining > floor:
            return True
        wait = self.github_reset.get(bucket, 0) - time.time()
        if wait > self.max_wait:
            return False
        with self._quota:  # One thread waits; the others queue behind it and then proceed.
            wait = self.github_reset.get(bucket, 0) - time.time()
            if self.github_remaining.get(bucket) == 0:
                self.waited += max(0, wait) + 1
                print("waiting %ds for GitHub's search quota to refill" % (max(0, wait) + 1), file=sys.stderr, flush=True)
                time.sleep(max(0, wait) + 1)
                self.github_remaining.pop(bucket, None)
        return True


def _gunzip(body):
    import io
    with gzip.GzipFile(fileobj=io.BytesIO(body)) as handle:
        out = handle.read(MAX_BYTES + 1)
    if len(out) > MAX_BYTES:
        raise NetError("decompressed response too large")
    return out


def _explain(host, status):
    if host == "api.github.com" and status in (403, 429):
        return "GitHub API rate limit reached (set GITHUB_TOKEN to raise it)"
    if status == 429:
        return "%s is rate limiting requests (HTTP 429)" % host
    return "%s returned HTTP %d" % (host, status)
