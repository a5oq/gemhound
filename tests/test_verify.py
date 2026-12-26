import unittest

from tests.support import Case, FakeClient, NetError, facts, parse_ref

from ghlib import verify


def codes(f):
    return {c for _, c, _ in verify.flags(f)}


class Flags(unittest.TestCase):
    def test_healthy_project_has_none(self):
        self.assertEqual(codes(facts()), set())

    def test_each_problem(self):
        for code, change in {
            "NOT_FOUND": {"exists": False}, "UNCHECKED": {"exists": None}, "ARCHIVED": {"archived": True},
            "ABANDONED": {"last_commit": "2015-01-01T00:00:00Z"}, "NO_LICENSE": {"license_class": "none"},
            "NOT_OPEN_SOURCE": {"license_class": "restricted", "license": "BUSL-1.1"}, "AGPL": {"license_class": "network-copyleft"},
            "DEPRECATED": {"packages": [{"ecosystem": "npm", "name": "x", "deprecated": True}]},
            "VULNERABLE": {"packages": [{"ecosystem": "npm", "name": "x", "version": "1", "advisories": ["GHSA-1"]}]},
            "MALWARE": {"packages": [{"ecosystem": "npm", "name": "x", "version": "1", "malware": [{"id": "MAL-1", "versions": [], "current": True}]}]},
            "PAST_MALWARE": {"packages": [{"ecosystem": "npm", "name": "x", "malware": [{"id": "MAL-1", "versions": ["2.1.1"], "current": False}]}]},
            "PACKAGE_MISMATCH": {"packages": [{"ecosystem": "npm", "name": "x", "links_back": False}]},
            "STAR_ANOMALY": {"stars": 20000, "forks": 40, "watchers": 10}, "PICKLE_WEIGHTS": {"pickle_files": ["a.bin"]},
            "ISSUES_IGNORED": {"issues": {"past_year_issues_count": 50, "past_year_issues_closed_count": 2}}}.items():
            with self.subTest(code):
                self.assertIn(code, codes(facts(**change)))


class Notices(unittest.TestCase):
    def test_maintainer_statements(self):
        for level, text in (("stop", "# App\n> [!CAUTION]\n>\n> ## Deprecated\n>\n> It was key"), ("stop", "# Deprecated!\n\nAs of"),
                            ("stop", "This repository is no longer maintained. Use X."), ("stop", "widget has been discontinued"),
                            ("warn", "**This application is in maintenance mode**. What?"), ("warn", "recommended for personal, non-production use.")):
            with self.subTest(text):
                self.assertEqual(verify.readme_notice(text, "widget")[0], level)

    def test_ordinary_text_is_not_a_notice(self):
        for text in ("Python 2 is no longer supported.", "The `foo` option is deprecated, use `bar`.", "# Widget\nActively maintained and ready for production.",
                     "Replaces request, which is deprecated.", "## Deprecated options\n- a"):
            with self.subTest(text):
                self.assertIsNone(verify.readme_notice(text, "widget"))


class Licences(unittest.TestCase):
    def test_classes(self):
        for name, kind in {"MIT": "permissive", "apache-2.0": "permissive", "GPL-3.0-or-later": "strong-copyleft", "AGPL-3.0-only": "network-copyleft",
                           "BUSL-1.1": "restricted", "Elastic-2.0": "restricted", "NOASSERTION": "custom", None: "none", "": "none"}.items():
            with self.subTest(name):
                self.assertEqual(verify.license_class(name), kind)

    def test_text_detection(self):
        self.assertEqual(verify.classify_license_text("Business Source License 1.1"), "BUSL-1.1")
        self.assertEqual(verify.classify_license_text("Permission is hereby\n granted, free of charge"), "MIT")
        self.assertEqual(verify.classify_license_text("Our Own Terms"), "")


class Lookup(Case):
    def test_falls_back_when_github_is_rate_limited(self):
        client = FakeClient({"api.github.com": NetError("limited", 403), "repos.ecosyste.ms": {"full_name": "a/b", "stargazers_count": 4}})
        meta, notes = verify.lookup(client, parse_ref("a/b"))
        self.assertTrue(meta["source"].startswith("ecosyste.ms"))
        self.assertEqual(notes, ["limited"])

    def test_missing_on_github_is_final(self):
        client = FakeClient({"repos.ecosyste.ms": {"full_name": "a/b"}})
        self.assertEqual(verify.lookup(client, parse_ref("a/b")), (None, ["not found"]))
        self.assertFalse(verify.verify(client, parse_ref("a/b"))["exists"])

    def test_private_repository_name_not_sent_elsewhere(self):
        client = FakeClient({"api.github.com": {"private": True, "full_name": "me/secret"}})
        verify.verify(client, parse_ref("me/secret"))
        self.assertEqual({u.split("/")[2] for u, _, _ in client.seen}, {"api.github.com"})

    def test_outage_is_unknown_not_missing(self):
        client = FakeClient({"": NetError("down", 503)})
        result = verify.verify(client, parse_ref("a/b"))
        self.assertIsNone(result["exists"])
        self.assertIn("UNCHECKED", {c for _, c, _ in result["flags"]})


class Packages(Case):
    def test_package_pointing_elsewhere_is_reported(self):
        client = FakeClient({"registry.npmjs.org": {"version": "1.0.0", "repository": {"url": "git+https://github.com/evil/clone.git"}},
                             "api.osv.dev": {}, "api.npmjs.org": {"downloads": 5}})
        self.assertIs(verify.package_facts(client, parse_ref("a/b"), "npm", "b")["links_back"], False)

    def test_shorthand_repository_field(self):
        client = FakeClient({"registry.npmjs.org": {"version": "1.0.0", "repository": "github:a/b"}, "api.osv.dev": {"vulns": [{"id": "GHSA-x"}]}})
        fact = verify.package_facts(client, parse_ref("a/b"), "npm", "b")
        self.assertIs(fact["links_back"], True)
        self.assertEqual(fact["advisories"], ["GHSA-x"])

    def test_hijacked_release_is_not_blamed_on_later_ones(self):
        record = {"id": "MAL-1", "affected": [{"package": {"name": "b"}, "versions": ["2.1.1"], "ranges": [{"events": [{"introduced": "0"}]}]}]}
        for version, current in (("3.0.0", False), ("2.1.1", True)):
            client = FakeClient({"registry.npmjs.org": {"version": version}, "api.osv.dev": {"vulns": [record]}})
            fact = verify.package_facts(client, parse_ref("a/b"), "npm", "b")
            self.assertEqual((fact["advisories"], fact["malware"][0]["current"]), ([], current))

    def test_names_come_from_the_right_table(self):
        client = FakeClient({"pyproject.toml": '[tool.x]\nname = "no"\n[project]\nname = "yes"\n', "package.json": '{"name":"p","private":true}'})
        self.assertEqual(verify.package_names(client, parse_ref("a/b")), [("pypi", "yes")])


class PublishedNames(Case):
    """Any stranger can publish a package that names this repository as its source."""

    def names(self, *versions):
        rows = [{"versionKey": {"system": "NPM", "name": n}, "relationProvenance": p} for n, p in versions]
        return verify._published_names(FakeClient({"packageversions": {"versions": rows}}), parse_ref("agenda/agenda"))

    def test_signed_builds_win_over_repackages(self):
        self.assertEqual(self.names(("@stranger/agenda", "UNVERIFIED_METADATA"), ("agenda", "SLSA_ATTESTATION"), ("agenda", "UNVERIFIED_METADATA")),
                         [("npm", "agenda")])

    def test_plain_name_wins_when_nothing_is_signed(self):
        self.assertEqual(self.names(("@stranger/agenda", "UNVERIFIED_METADATA"), ("agenda", "UNVERIFIED_METADATA")), [("npm", "agenda")])



if __name__ == "__main__":
    unittest.main()
