import unittest

from tests.support import Case, FakeClient, NetError, Run, facts, parse_ref, source_facts

from ghlib import evidence, rank, report


class Base(Case):
    def setUp(self):
        super().setUp()
        self.run_ = Run.create(self.config, "test need")

    def add(self, name, f=None, s=None, box=None, pages=()):
        ref = parse_ref(name)
        self.run_.record(ref, "facts", facts(**(f or {})))
        if s is not None:
            self.run_.record(ref, "source", source_facts(**s))
        if box is not None:
            self.run_.record(ref, "sandbox", box)
        for domain in pages:
            self.run_.record(ref, "page", {"url": "https://%s/x" % domain, "domain": domain, "state": "confirmed", "independent": True, "kind": "review"})
        return {"repo": name, "functionality": {"score": 8, "why": "read the code"}, "relevance": {"score": 8, "why": "fits"}}

    def rank(self, *entries, **extra):
        return rank.evaluate(self.run_, dict({"candidates": list(entries)}, **extra))["rows"]


class Status(Base):
    """A status must be earned by a recorded check."""

    def test_ladder(self):
        passed = {"passed": True, "expect": "ok", "stage": "run", "run": "x", "image": "i"}
        rows = {r["ref"].short: r for r in self.rank(
            self.add("a/meta"), self.add("a/read", s={}), self.add("a/seen", s={}, pages=("x.com", "y.com")),
            self.add("a/once", s={}, pages=("x.com",)), self.add("a/ran", s={}, box=passed),
            self.add("a/failed", s={}, box=dict(passed, passed=False)),
            self.add("a/dead", {"flags": [["stop", "ARCHIVED", "archived"]]}, s={}, box=passed))}
        self.assertEqual({k: v["status"] for k, v in rows.items()}, {
            "a/meta": "Unverified", "a/read": "Source-code inspected", "a/seen": "Independently verified", "a/once": "Source-code inspected",
            "a/ran": "Successfully tested", "a/failed": "Source-code inspected", "a/dead": "Broken or abandoned"})
        self.assertTrue(all(v["status"] in rank.STATUS for v in rows.values()))
        self.assertLess(rows["a/meta"]["confidence"], rows["a/read"]["confidence"])
        self.assertLess(rows["a/read"]["confidence"], rows["a/ran"]["confidence"])

    def test_assessment_cannot_claim_a_status(self):
        entry = dict(self.add("a/b"), status="Successfully tested", confidence=100, sandbox={"passed": True})
        row = self.rank(entry)[0]
        self.assertEqual((row["status"], row["confidence_label"]), ("Unverified", "Low"))

    def test_unverified_candidate_refused(self):
        with self.assertRaisesRegex(rank.AssessmentError, "never verified"):
            self.rank({"repo": "made/up", "functionality": {"score": 9, "why": "x"}, "relevance": {"score": 9, "why": "x"}})


class Scoring(Base):
    def test_specified_default_weights(self):
        self.assertEqual(rank.PROFILES["default"], {"functionality": 25, "relevance": 25, "code_quality": 10, "security": 10, "maintenance": 10,
                                                    "install": 10, "cost_license": 5, "evidence": 5})
        for name, profile in rank.PROFILES.items():
            self.assertEqual((name, sum(profile.values())), (name, 100))

    def test_weights_rescale(self):
        self.assertAlmostEqual(sum(rank.weights("default", {"security": 50}).values()), 100)
        for bad in ({"speed": 1}, {"security": -1}, {k: 0 for k in rank.CRITERIA}):
            with self.assertRaises(rank.AssessmentError):
                rank.weights("default", bad)

    def test_popularity_alone_changes_nothing(self):
        rows = self.rank(self.add("a/small", {"stars": 40}, {}), self.add("a/huge", {"stars": 400000}, {}))
        self.assertEqual(rows[0]["total"], rows[1]["total"])

    def test_reasons_are_required(self):
        for broken in ({"functionality": {"score": 9}}, {"functionality": {"score": 11, "why": "x"}}, {"functionality": 9}, {"relevance": None},
                       {"overrides": {"relevance": {"score": 9, "why": "x"}}}, {"overrides": {"install": {"score": 9}}}):
            with self.subTest(broken), self.assertRaises(rank.AssessmentError):
                self.rank(dict(self.add("a/b"), **broken))

    def test_requirements_drive_relevance(self):
        reqs = [{"id": "offline", "must": True}, {"id": "dark mode"}]
        good = dict(self.add("a/good"), meets={"offline": "yes", "dark mode": "no"})
        unsure = dict(self.add("a/unsure"), meets={})
        bad = dict(self.add("a/bad"), meets={"offline": "no", "dark mode": "yes"})
        rows = {r["ref"].short: r for r in self.rank(good, unsure, bad, requirements=reqs)}
        self.assertEqual(rows["a/bad"]["blocked"], ["misses a must-have: offline"])
        self.assertGreater(rows["a/good"]["scores"]["relevance"]["score"], rows["a/unsure"]["scores"]["relevance"]["score"])
        self.assertIn("unknown: offline", rows["a/unsure"]["scores"]["relevance"]["why"])

    def test_serious_finding_blocks_until_explained(self):
        found = {"findings": [{"id": "exec-decoded", "level": "high", "file": "a.py", "line": 1, "meaning": "m", "code": "c"}]}
        entry = self.add("a/b", s=found)
        self.assertTrue(self.rank(entry)[0]["blocked"])
        self.assertEqual(self.rank(dict(entry, cleared={"exec-decoded": "test vector"}))[0]["blocked"], [])

    def test_dead_projects_never_win(self):
        dead = self.add("a/dead", {"flags": [["stop", "ARCHIVED", "archived by its owner"]]}, {})
        dead["functionality"]["score"] = 10
        self.assertEqual([r["ref"].short for r in self.rank(dead, self.add("a/live"))], ["a/live", "a/dead"])

    def test_unknown_is_neutral_and_visible(self):
        row = self.rank(self.add("a/b"))[0]
        self.assertIsNone(row["scores"]["code_quality"]["score"])
        self.assertEqual(row["filled"]["code_quality"], 5.0)

    def test_stability_reports_a_flip(self):
        safe = self.add("a/safe", {"scorecard": {"score": 9}}, {})
        fit = self.add("a/fit", {"packages": [{"ecosystem": "npm", "name": "x", "version": "1", "advisories": ["1", "2"]}]}, {})
        fit["functionality"]["score"] = 10
        result = rank.evaluate(self.run_, {"candidates": [safe, fit]})
        self.assertGreater(result["stability"]["tried"], 15)
        self.assertTrue(result["stability"]["losses"])


class Report(Base):
    def render(self, assessment, links=None):
        return report.markdown(rank.evaluate(self.run_, assessment), assessment, self.run_.read("run.json"), links or {}, 1500)

    def test_contains_every_promised_part(self):
        best = dict(self.add("a/best", s={}, pages=("x.com", "y.com")), pros=["fast"], cons=["young"], install="pip install best", compat="Python 3.9+",
                    docs="https://docs.example/ok", videos=[{"title": "Demo", "url": "https://youtu.be/ok"}, {"title": "Gone", "url": "https://youtu.be/dead"}])
        other = self.add("a/other", {"stars": 90000}, {})
        other["functionality"]["score"] = 6
        text = self.render({"need": "a tool", "candidates": [other, best], "rejected": [{"repo": "z/z", "why": "toy"}]},
                           {"https://docs.example/ok": "ok", "https://youtu.be/ok": "ok", "https://youtu.be/dead": "missing"})
        for part in ("Best overall: [a/best]", "Alternative", "best open source", "hidden gem", "https://github.com/a/best", "Documentation", "Demo", "**Advantages**",
                     "**Disadvantages**", "**Compatibility:**", "**Install**", "**Security and risks**", "Verification: Independently verified", "Confidence",
                     "Why a/best wins", "Ruled out", "How this was checked", "Not executed"):
            self.assertIn(part, text)
        self.assertNotIn("youtu.be/dead", text)

    def test_says_when_nothing_fits(self):
        text = self.render({"need": "x", "candidates": [self.add("a/dead", {"flags": [["stop", "ARCHIVED", "archived by its owner"]]})]})
        self.assertIn("No suitable solution found", text)
        self.assertIn("archived by its owner", text)

    def test_weak_projects_are_not_recommended(self):
        weak = self.add("a/weak")
        weak["functionality"]["score"] = weak["relevance"]["score"] = 2
        text = self.render({"need": "x", "candidates": [self.add("a/ok", s={}), weak]})
        self.assertIn("Considered, not recommended", text)
        self.assertNotIn("## a/weak", text)

    def test_untrusted_text_cannot_break_the_report(self):
        text = self.render({"need": "x", "candidates": [self.add("a/b", {"description": "evil\n# Heading\x1b[2J | cell"}, {})]})
        self.assertNotIn("\n# Heading", text)
        self.assertNotIn("\x1b", text)


class Verdict(Base):
    def warn(self, verdict):
        entries = [dict(self.add("a/best-lib", s={}), functionality={"score": 9, "why": "x"}), self.add("a/other")]
        assessment = {"candidates": entries, "verdict": verdict}
        return report.verdict_warning(rank.evaluate(self.run_, assessment), assessment)

    def test_verdict_must_agree_with_the_ranking(self):
        self.assertIn("a/best-lib scored highest", self.warn("Use Other. Best Lib is second."))
        self.assertIsNone(self.warn("Best Lib, though Other is close."))
        self.assertIsNone(self.warn("Take the first one."))


class Pages(Case):
    def check(self, body, url="https://blog.example/x", ref="acme/planka"):
        return evidence.check_page(FakeClient({"": body}), parse_ref(ref), url)

    def test_states(self):
        self.assertEqual(self.check("<title>A year with Planka</title> I like it a lot")["state"], "confirmed")
        self.assertEqual(self.check("<title>T</title> Planka is fast. Planka is small. I like Planka.")["state"], "confirmed")
        self.assertEqual(self.check("<title>Why we use Wekan</title> We also tried Planka.")["state"], "brief-mention")
        self.assertEqual(self.check('<title>Planka</title><a href="https://github.com/Acme/Planka">x</a>')["match"], "links to the project")
        self.assertEqual(self.check("nothing here")["state"], "not-mentioned")
        self.assertEqual(self.check(NetError("gone", 404))["state"], "missing")
        self.assertEqual(self.check(NetError("blocked", 403))["state"], "unreachable")

    def test_short_common_names_need_a_link(self):
        self.assertEqual(self.check("we can go now", ref="acme/can")["state"], "not-mentioned")

    def test_video_checked_by_title(self):
        page = self.check({"title": "Planka tour", "author_name": "Someone"}, "https://www.youtube.com/watch?v=1")
        self.assertEqual((page["state"], page["title"]), ("confirmed", "Planka tour (by Someone)"))

    def test_own_pages_are_not_independent(self):
        ref = parse_ref("acme/planka")
        for url, homepage, expected in (("https://github.com/acme/planka/wiki", "", False), ("https://docs.planka.app/x", "https://planka.app", False),
                                        ("https://acme.github.io/planka", "", False), ("https://blog.example/x", "https://planka.app", True)):
            with self.subTest(url):
                page = {"url": url, "domain": url.split("/")[2]}
                self.assertIs(evidence.is_independent(ref, page, homepage), expected)


if __name__ == "__main__":
    unittest.main()
