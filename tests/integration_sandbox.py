"""Runs a real container. Skipped unless GEMHOUND_DOCKER_TEST=1; CI runs it on Linux."""
import os
import unittest

from tests.support import Case

from ghlib import sandbox


@unittest.skipUnless(os.environ.get("GEMHOUND_DOCKER_TEST") == "1", "set GEMHOUND_DOCKER_TEST=1 with Docker running")
class RealContainer(Case):
    IMAGE = "python:3.12-alpine"

    def run_in(self, command, expect="", setup=""):
        root = self.tree({"mod.py": "def add(a, b):\n    return a + b\n"})
        return sandbox.test(self.config, root, "test", self.IMAGE, setup, command, expect)

    def test_working_project_passes(self):
        self.assertTrue(self.run_in("python -c 'import mod; print(mod.add(2, 3))'", "^5$")["passed"])

    def test_broken_project_fails(self):
        self.assertFalse(self.run_in("python -c 'import missing'")["passed"])

    def test_setup_result_reaches_the_test_step(self):
        self.assertTrue(self.run_in("cat made.txt", "ready", setup="echo ready > made.txt")["passed"])

    def test_no_network_during_the_test(self):
        code = "import socket; socket.create_connection((\"1.1.1.1\", 443), 3)"
        self.assertFalse(self.run_in("python -c '%s'" % code)["passed"])

    def test_not_root_and_system_is_read_only(self):
        self.assertTrue(self.run_in("test \"$(id -u)\" != 0 && ! touch /etc/x 2>/dev/null && echo locked", "locked")["passed"])

    def test_host_environment_is_not_visible(self):
        os.environ["GEMHOUND_CANARY"] = "leaked-value"
        self.assertTrue(self.run_in("! env | grep -q leaked-value && echo hidden", "hidden")["passed"])


if __name__ == "__main__":
    unittest.main()
