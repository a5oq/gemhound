import os
import unittest

from tests.support import Case, FakeClient, NetError, parse_ref

from ghlib import discover, providers


def hit(ref, **extra):
    return dict({"ref": parse_ref(ref), "title": ref, "url": "", "description": extra.pop("d", "")}, **extra)


class Providers(Case):
    """Contract tests: each provider against the response shape its service documents."""

    def test_github_drops_private_repositories(self):
        item = {"full_name": "a/b", "html_url": "u", "private": False, "stargazers_count": 3, "license": {"spdx_id": "MIT"}}
        client = FakeClient({"api.github.com": {"items": [item, dict(item, full_name="me/secret", private=True)] + [
            dict(item, full_name="a/c%d" % i) for i in range(3)]}}, self.config)
        names = [h["title"] for h in providers.github(client, "kanban board", 5)]
        self.assertNotIn("me/secret", names)
        self.assertIn("a/b", names)
        self.assertIn("is%3Apublic", client.seen[0][0])

    def test_shapes(self):
        cases = {
            "npm": ({"objects": [{"downloads": {"monthly": 9}, "package": {"name": "x", "links": {"npm": "n",
                                                                                          "repository": "git+https://github.com/a/b.git"}}}]}, "github.com/a/b"),
            "crates": ({"crates": [{"name": "x", "repository": "https://github.com/a/b"}]}, "github.com/a/b"),
            "rubygems": ([{"name": "x", "source_code_uri": "https://github.com/a/b"}], "github.com/a/b"),
            "packagist": ({"results": [{"name": "x/y", "repository": "https://github.com/a/b"}]}, "github.com/a/b"),
            "nuget": ({"data": [{"id": "X", "projectUrl": "https://github.com/a/b"}]}, "github.com/a/b"),
            "skills_sh": ({"skills": [{"id": "a/b/s", "source": "a/b", "skillId": "s", "installs": 4}]}, "github.com/a/b//s"),
            "mcp_registry": ({"servers": [{"server": {"name": "io.x/pg", "repository": {"url": "https://github.com/a/b"}}}]}, "github.com/a/b"),
            "hf_models": ([{"id": "a/b", "tags": ["license:mit"], "likes": 1}], "huggingface.co/a/b"),
            "gitlab": ([{"path_with_namespace": "a/b", "web_url": "u", "star_count": 5}], "gitlab.com/a/b"),
            "codeberg": ({"data": [{"full_name": "a/b", "html_url": "u"}]}, "codeberg.org/a/b"),
            "github_topics": ({"repositories": [{"full_name": "a/b", "html_url": "https://github.com/a/b"}]}, "github.com/a/b"),
            "hacker_news": ({"hits": [{"objectID": "1", "title": "t", "url": "https://github.com/a/b", "points": 3}]}, "github.com/a/b"),
            "hn_comments": ({"hits": [{"objectID": "1", "comment_text": "try github.com/a/b"}]}, "github.com/a/b"),
            "stackexchange": ({"items": [{"title": "t", "link": "l", "body": "https://github.com/a/b"}]}, "github.com/a/b"),
            "reddit_archive": ({"data": [{"title": "t", "subreddit": "selfhosted", "selftext": "https://github.com/a/b", "created_utc": 1}]}, "github.com/a/b"),
            "youtube": ({"items": [{"id": {"videoId": "v"}, "snippet": {"title": "t", "description": "github.com/a/b"}}]}, "github.com/a/b"),
        }
        os.environ["YOUTUBE_API_KEY"] = "k"
        self.assertEqual(set(cases) | {"github", "github_gems", "hf_spaces"}, set(providers.PROVIDERS))
        for name, (payload, key) in cases.items():
            with self.subTest(name):
                hits = providers.PROVIDERS[name][0](FakeClient({"": payload}, self.config), "postgres tools", 5)
                self.assertEqual(hits[0]["ref"].key, key)

    def test_youtube_key_stays_out_of_the_url(self):
        os.environ["YOUTUBE_API_KEY"] = "secret-key"
        client = FakeClient({"": {"items": []}})
        providers.youtube(client, "x", 5)
        self.assertNotIn("secret-key", client.seen[0][0])

    def test_selection(self):
        self.assertNotIn("youtube", providers.select("deep", "any", None))
        self.assertIn("skills_sh", providers.select("quick", "skill", None))
        self.assertNotIn("npm", providers.select("quick", "library", "rust"))
        self.assertIn("crates", providers.select("quick", "library", "Rust"))
        self.assertNotIn("reddit_archive", providers.select("quick", "app", None))


class Search(Case):
    def test_one_broken_source_does_not_stop_the_rest(self):
        client = FakeClient({"registry.npmjs.org": {"objects": [{"package": {"name": "x"}}]},
                             "hn.algolia.com": NetError("down", 503), "api.github.com": {"unexpected": 1, "items": [{}]}}, self.config)
        results, status, _ = discover.run_search(client, ["a b"], "quick", "library", "javascript", 5)
        self.assertEqual(status["npm"]["hits"], 1)
        self.assertEqual(status["hacker_news"]["errors"], ["down"])
        self.assertIn("unexpected response shape", status["github"]["errors"][0])


class Merge(unittest.TestCase):
    def test_same_repository_from_two_sources_is_one_candidate(self):
        pool, _ = discover.merge([("github", "q", [hit("a/b", stars=10)]), ("npm", "q", [hit("A/B", downloads=5, package="npm:b")])])
        self.assertEqual(len(pool), 1)
        cand = next(iter(pool.values()))
        self.assertEqual((cand["stars"], cand["downloads"], set(cand["sources"])), (10, 5, {"github", "npm"}))

    def test_stars_do_not_change_the_order(self):
        def names(stars):
            pool, _ = discover.merge([("github", "q", [hit("x/kanban", d="kanban board", stars=stars), hit("y/other", d="todo", stars=99999)])])
            return [c["key"] for c in discover.order(pool, ["kanban board"], 1500)]
        self.assertEqual(names(1), names(500000))
        self.assertEqual(names(1)[0], "github.com/x/kanban")

    def test_archived_and_off_kind_results_sink(self):
        pool, _ = discover.merge([("github", "q", [hit("a/old", d="design skill for claude", archived=True), hit("a/lib", d="design system for react"),
                                                   hit("a/good", d="design skill for claude")])])
        self.assertEqual(discover.order(pool, ["design"], 1500, "skill")[0]["key"], "github.com/a/good")

    def test_shortlist_has_room_for_proven_and_small_projects(self):
        many = [hit("n/kanban%d" % i, d="kanban board", stars=2) for i in range(40)]
        many += [hit("big/plane", d="kanban tracker", stars=60000), hit("small/gem", d="kanban", stars=300)]
        pool, _ = discover.merge([("github", "q", many)])
        keys = [c["key"] for c in discover.shortlist(discover.order(pool, ["kanban board"], 1500), 12)]
        self.assertEqual(len(keys), 12)
        self.assertIn("github.com/big/plane", keys)
        self.assertIn("github.com/small/gem", keys)

    def test_renamed_repositories_are_merged(self):
        pool, _ = discover.merge([("github", "q", [hit("acme/tool", stars=9, d="x")]), ("hn_comments", "q", [hit("old/tool")])])
        discover.enrich(FakeClient({"ecosyste.ms": {"full_name": "acme/tool", "stargazers_count": 9}}), pool)
        self.assertEqual({k: set(v["sources"]) for k, v in pool.items()}, {"github.com/acme/tool": {"github", "hn_comments"}})

    def test_off_topic_threads_removed(self):
        threads = [{"title": "What is the best Battleship AI?"}, {"title": "Unity networking in 2026"}]
        self.assertEqual(discover.relevant_threads(threads, ["unity networking"]), threads[1:])


class Lists(Case):
    def test_mine_matches_and_skips_the_list_itself(self):
        readme = "- [Foo](https://github.com/a/foo) - Unity networking\n- [Bar](https://github.com/a/bar) - cooking\n[me](https://github.com/x/awesome)"
        client = FakeClient({"raw.githubusercontent.com/x/awesome": readme})
        self.assertEqual([h["ref"].short for h in discover.mine(client, "x/awesome", "unity")], ["a/foo"])

    def test_similar_prefers_topics_the_project_uses_about_itself(self):
        meta = {"full_name": "a/planka", "description": "Self-hosted Kanban for teams", "topics": ["docker", "react", "kanban"], "stargazers_count": 1,
                "forks_count": 0, "open_issues_count": 0, "created_at": "", "pushed_at": "", "size": 1, "archived": False, "fork": False}
        queries, _ = discover.queries_like(FakeClient({"api.github.com": meta}), parse_ref("a/planka"))
        self.assertEqual(queries, ["kanban", "planka alternative"])


if __name__ == "__main__":
    unittest.main()
