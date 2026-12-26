import ast
import contextlib
import io
import json
import re
import sys
import unittest
from unittest import mock

from tests.support import ROOT, SKILL, Case, Run, facts, parse_ref

from ghlib import __version__, cli, project, source


def call(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class Cli(Case):
    def test_usage_errors_are_explained(self):
        for argv, message in ((("verify", "nonsense"), "not a repository"), (("discover",), "--query"), (("rank", "none.json"), "no run found"),
                              (("discover", "-q", "x", "--source", "bing"), "unknown source"), (("verify", "a/b", "--run", "nope"), "no run named"),
                              (("verify", "a/b", "--run", "../../etc"), "no run named")):
            with self.subTest(argv):
                code, _, err = call(*argv)
                self.assertEqual(code, 2)
                self.assertIn(message, err)

    def test_offline_search_reports_failure_not_absence(self):
        code, out, _ = call("--offline", "discover", "-q", "kanban")
        self.assertEqual(code, 1)
        self.assertIn("GitHub search failed", out)

    def test_sandbox_needs_approval_then_inspection(self):
        with mock.patch("ghlib.sandbox.test") as test:
            code, out, _ = call("sandbox", "a/b", "--image", "node:22", "--test", "npm test")
            self.assertEqual(code, 2)
            self.assertIn("Nothing was run", out)
            code, _, err = call("sandbox", "a/b", "--image", "node:22", "--test", "npm test", "--approved")
            self.assertEqual(code, 2)
            self.assertIn("inspect a/b first", err)
            test.assert_not_called()

    def test_report_round_trip(self):
        run = Run.create(self.config, "need")
        run.record(parse_ref("a/b"), "facts", facts())
        path = self.tmp / "a.json"
        path.write_text(json.dumps({"candidates": [{"repo": "a/b", "functionality": {"score": 9, "why": "w"}, "relevance": {"score": 9, "why": "w"}}]}), encoding="utf-8")
        code, out, _ = call("report", str(path), "-o", str(self.tmp / "r.md"), "--weight", "security=30")
        self.assertEqual(code, 0)
        self.assertIn("a/b", out)
        self.assertIn("Best overall", (self.tmp / "r.md").read_text(encoding="utf-8"))

    def test_clean_stays_inside_the_cache(self):
        (self.config.cache_dir / "clones" / "x").mkdir(parents=True)
        (self.config.cache_dir / "mine.txt").write_text("keep", encoding="utf-8")
        self.assertEqual(call("clean")[0], 0)
        self.assertFalse((self.config.cache_dir / "clones").exists())
        self.assertTrue((self.config.cache_dir / "mine.txt").exists())


class Project(Case):
    def test_profile(self):
        root = self.tree({"package.json": '{"dependencies":{"react":"19","next":"16"},"engines":{"node":">=22"}}', "src/a.ts": "x", "src/a.test.ts": "x",
                          "api/pyproject.toml": '[project]\nrequires-python = ">=3.11"\ndependencies = ["fastapi>=0.1", "httpx[http2]"]\n',
                          "node_modules/x/package.json": '{"dependencies":{"hidden":"1"}}'})
        p = project.profile(root)
        self.assertEqual(p["frameworks"], ["FastAPI", "Next.js", "React"])
        self.assertEqual(p["dependencies"], ["fastapi", "httpx", "next", "react"])
        self.assertIn("tests", p["has"])
        self.assertIn("ci", p["missing"])
        self.assertEqual(p["runtimes"], {"node": ">=22", "python": ">=3.11"})

    def test_broken_manifest_is_skipped(self):
        self.assertEqual(project.profile(self.tree({"package.json": "{"}))["dependencies"], [])


class Package(unittest.TestCase):
    """The published files follow the Agent Skills spec and agree with one another."""

    def setUp(self):
        self.text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.meta = source.frontmatter(self.text)

    def test_frontmatter(self):
        self.assertEqual(self.meta["name"], SKILL.name)
        self.assertRegex(self.meta["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        self.assertTrue(1 <= len(self.meta["description"]) <= 1024)
        self.assertLessEqual(len(self.meta["compatibility"]), 500)
        self.assertLessEqual(set(self.meta), {"name", "description", "license", "compatibility", "metadata", "allowed-tools"})
        for key in ("description", "compatibility"):  # Unquoted YAML breaks on these.
            self.assertNotRegex(self.meta[key], r": | #")

    def test_size_stays_small(self):
        self.assertLess(self.text.count("\n"), 200)
        self.assertLess(len(self.text.split()), 1800)

    def test_links_resolve(self):
        for path in [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), *SKILL.rglob("*.md")]:
            for link in re.findall(r"\]\((?!https?:|#|mailto:)([^)#\s]+)", path.read_text(encoding="utf-8")):
                with self.subTest("%s: %s" % (path.name, link)):
                    self.assertTrue((path.parent / link).exists())

    def test_documented_commands_and_options_exist(self):
        parser = cli.build_parser()
        commands = parser._subparsers._group_actions[0].choices
        for path in [ROOT / "README.md", *(ROOT / "docs").glob("*.md"), *SKILL.rglob("*.md")]:
            for line in re.findall(r"(?:gemhound|gemhound\.py\"?) ([a-z]+(?: [^\n`]*)?)", path.read_text(encoding="utf-8")):
                name = line.split()[0]
                if name not in commands:
                    continue
                known = {o for a in commands[name]._actions for o in a.option_strings}
                for option in re.findall(r"(?<!\S)--[a-z-]+", re.sub(r"\"[^\"]*\"", "", line)):
                    with self.subTest("%s: %s %s" % (path.name, name, option)):
                        self.assertIn(option, known)

    def test_versions_agree(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual({plugin["version"], __version__}, {__version__})
        self.assertIn('version: "%s"' % __version__, self.text)
        self.assertIn("[%s]" % __version__, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))

    def test_plugin_and_marketplace_names_match(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual([p["name"] for p in market["plugins"]], [plugin["name"]])

    @unittest.skipUnless(hasattr(sys, "stdlib_module_names"), "needs Python 3.10+")
    def test_standard_library_only(self):
        for path in (SKILL / "scripts").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
                for name in names:
                    self.assertIn(name.split(".")[0], sys.stdlib_module_names | {"ghlib"}, path.name)


if __name__ == "__main__":
    unittest.main()
