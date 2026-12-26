import http.server
import os
import threading
import unittest
from unittest import mock

from tests.support import Case, NetError, parse_ref

from ghlib import net
from ghlib.config import Config
from ghlib.models import clean, extract_refs, has_invisible, terms


class Refs(unittest.TestCase):
    def test_accepted_forms(self):
        for text, key in {
            "Owner/Repo": "github.com/owner/repo", "https://github.com/o/r/tree/main/x": "github.com/o/r",
            "git+https://github.com/o/r.git": "github.com/o/r", "git@github.com:o/r.git": "github.com/o/r",
            "anthropics/skills//frontend-design": "github.com/anthropics/skills//frontend-design",
            "https://github.com/o/r//my-skill": "github.com/o/r//my-skill",
            "https://gitlab.com/group/sub/proj/-/issues": "gitlab.com/group/sub/proj",
            "hf:openai/whisper-small": "huggingface.co/openai/whisper-small"}.items():
            with self.subTest(text):
                self.assertEqual(parse_ref(text).key, key)

    def test_rejected_forms(self):
        for text in ("", "word", "https://github.com/topics/mcp", "../..", "https://example.com/a/b", "a/b/c"):
            with self.subTest(text):
                self.assertIsNone(parse_ref(text))

    def test_extracts_from_escaped_html_without_duplicates(self):
        text = 'see <a href="https:&#x2F;&#x2F;github.com&#x2F;a&#x2F;b">x</a>, https://github.com/A/B. and github.com/c/d)'
        self.assertEqual([r.key for r in extract_refs(text)], ["github.com/a/b", "github.com/c/d"])


class Text(unittest.TestCase):
    def test_clean_removes_control_and_hidden_characters(self):
        self.assertEqual(clean("a\x1b[31m\u202eb\U000e0041\nc"), "a [31mb c")

    def test_hidden_instructions_detected_but_emoji_joiners_allowed(self):
        self.assertTrue(has_invisible("hi" + "".join(chr(0xE0000 + ord(c)) for c in "ignore")))
        self.assertFalse(has_invisible("family \U0001F468\u200d\U0001F469\u200d\U0001F467"))

    def test_terms_match_word_forms(self):
        for a, b in (("networking", "networks"), ("extraction", "extract"), ("tables", "table"), ("pdfs", "pdf"), ("scheduling", "schedule")):
            with self.subTest(a):
                self.assertEqual(terms(a), terms(b))


class Safety(Case):
    def test_private_and_odd_urls_refused(self):
        for url in ("http://127.0.0.1/", "http://169.254.169.254/latest", "http://10.0.0.8/", "http://[::1]/",
                    "file:///etc/passwd", "ftp://example.com/", "https://user:pw@example.com/"):
            with self.subTest(url), self.assertRaises(NetError):
                net.assert_public(url)

    def test_hostname_resolving_to_private_address_refused(self):
        with mock.patch.object(net, "_resolve", return_value={"192.168.1.5"}), self.assertRaises(NetError):
            net.assert_public("https://innocent.example/")

    def _serve(self, handler):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def test_token_not_forwarded_to_another_host(self):
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                got.append((self.path, self.headers.get("Authorization")))
                if self.path == "/start":
                    self.send_response(302)
                    self.send_header("Location", "http://localhost:%d/end" % self.server.server_address[1])
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    self.wfile.write(b"ok")

            def log_message(self, *args):
                pass
        port = self._serve(Handler)
        with mock.patch.object(net, "assert_public"):
            net.Client(self.config).get("http://127.0.0.1:%d/start" % port, headers={"Authorization": "Bearer secret"})
        self.assertEqual(got, [("/start", "Bearer secret"), ("/end", None)])

    def test_redirect_to_private_address_refused(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data")
                self.end_headers()

            def log_message(self, *args):
                pass
        port = self._serve(Handler)
        real = net.assert_public
        allow = "http://127.0.0.1:%d/" % port
        with mock.patch.object(net, "assert_public", lambda u: None if u.startswith(allow) else real(u)):
            with self.assertRaisesRegex(NetError, "non-public"):
                net.Client(self.config).get(allow)

    def test_token_only_sent_to_github_api(self):
        os.environ["GITHUB_TOKEN"] = "secret"
        client = net.Client(Config())
        sent = {}

        def fake_open(request, timeout):
            sent[request.host] = request.get_header("Authorization")
            raise OSError("stop")
        with mock.patch.object(net, "assert_public"), mock.patch.object(client.opener, "open", fake_open):
            for url in ("https://api.github.com/x", "https://repos.ecosyste.ms/x"):
                with self.assertRaises(NetError):
                    client.get(url, retries=0)
        self.assertEqual(sent, {"api.github.com": "Bearer secret", "repos.ecosyste.ms": None})

    def test_cache_and_offline(self):
        client = net.Client(self.config, offline=True)
        with self.assertRaisesRegex(NetError, "offline"):
            client.get("https://example.com/")
        client._write_cache(client._cache_file("GET", "https://example.com/", None), net.Response("https://example.com/", 200, b"hi\nyou", {}))
        self.assertEqual(client.get("https://example.com/").text, "hi\nyou")


class Settings(Case):
    def test_bad_values_ignored_with_warning(self):
        (self.tmp / "config.json").write_text('{"http_timeout": "soon", "nope": 1, "gem_max_stars": 900}', encoding="utf-8")
        config = Config()
        self.assertEqual((config["http_timeout"], config["gem_max_stars"], len(config.warnings)), (15, 900, 2))

    def test_broken_file_does_not_crash(self):
        (self.tmp / "config.json").write_text("{", encoding="utf-8")
        self.assertEqual(len(Config().warnings), 1)

    def test_gh_login_is_opt_in(self):
        with mock.patch("ghlib.config.subprocess.run") as run, mock.patch("ghlib.config.shutil.which", return_value="gh"):
            self.assertEqual(self.config.github_token, "")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
