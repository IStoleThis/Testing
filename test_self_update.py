import io
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import main

OLD = b"def main():\n    print('old')\n"
NEW = b"def main():\n    print('new')\n"


class SelfUpdateTests(unittest.TestCase):
    """main.py checks for a newer version of itself when it starts."""

    def setUp(self):
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.root = Path(self.context.enter_context(tempfile.TemporaryDirectory()))
        self.script = self.root / "main.py"
        self.script.write_bytes(OLD)
        self.script.chmod(0o755)
        self.output = io.StringIO()
        self.context.enter_context(redirect_stdout(self.output))
        self.context.enter_context(patch.object(main, "SCRIPT_PATH", str(self.script)))
        self.context.enter_context(patch.object(main, "CURRENT_DIRECTORY", str(self.root)))
        self.context.enter_context(patch.dict(os.environ, {}, clear=False))
        os.environ.pop("ALTSERVER_SCRIPT_UPDATED", None)
        os.environ.pop("ALTSERVER_SCRIPT_NO_UPDATE", None)
        self.execv = self.context.enter_context(patch.object(main.os, "execv"))

    COMMIT = "0123456789abcdef0123456789abcdef01234567"

    def serve(self, content, commit_answer=None):
        """Answers the GitHub API's commit lookup with COMMIT and every other URL with content."""
        self.downloaded = []

        def get(url, **kwargs):
            if url.startswith("https://api.github.com/"):
                if isinstance(commit_answer, Exception):
                    raise commit_answer
                return Mock(text=(commit_answer or self.COMMIT) + "\n", raise_for_status=Mock())
            self.downloaded.append(url)
            return Mock(content=content)
        return patch.object(main.requests, "get", side_effect=get)

    def test_main_py_comes_from_the_newest_commit(self):
        # A branch URL can be served from a cache for 5 minutes after a push, a commit URL is always current
        with self.serve(NEW):
            main.SelfUpdate()
        self.assertEqual(self.downloaded, [f"https://raw.githubusercontent.com/{main.SCRIPT_REPO}/{self.COMMIT}/main.py"])
        self.assertEqual(self.script.read_bytes(), NEW)

    def test_branch_url_is_used_when_the_commit_lookup_fails(self):
        for answer in [requests.ConnectionError("offline"), "API rate limit exceeded"]:
            with self.subTest(answer=answer), self.serve(OLD, commit_answer=answer):
                main.SelfUpdate()
                self.assertEqual(self.downloaded, [main.SCRIPT_URL])

    def test_newer_version_is_installed_and_the_script_restarts(self):
        with self.serve(NEW):
            main.SelfUpdate()
        self.assertEqual(self.script.read_bytes(), NEW)
        self.assertEqual((self.root / "main.py.old").read_bytes(), OLD)
        self.assertEqual(self.script.stat().st_mode & 0o777, 0o755)
        self.execv.assert_called_once_with(sys.executable, [sys.executable, str(self.script)] + sys.argv[1:])
        self.assertEqual(os.environ.get("ALTSERVER_SCRIPT_UPDATED"), "1")

    def test_same_version_does_nothing(self):
        with self.serve(OLD):
            main.SelfUpdate()
        self.execv.assert_not_called()
        self.assertFalse((self.root / "main.py.old").exists())
        self.assertEqual(self.output.getvalue(), "")

    def test_bad_download_keeps_the_script_and_carries_on(self):
        for content in [b"404: Not Found", b"<html>rate limited</html>", b"def main(:\n", b"print('no main')\n"]:
            with self.subTest(content=content), self.serve(content):
                main.SelfUpdate()
                self.assertEqual(self.script.read_bytes(), OLD)
        response = Mock(raise_for_status=Mock(side_effect=requests.HTTPError("503")))
        with patch.object(main.requests, "get", return_value=response):
            main.SelfUpdate()
        self.execv.assert_not_called()
        self.assertIn("Could not check for script updates", self.output.getvalue())
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["main.py"])

    def test_restarted_script_does_not_check_again(self):
        os.environ["ALTSERVER_SCRIPT_UPDATED"] = "1"
        with patch.object(main.requests, "get") as get:
            main.SelfUpdate()
        get.assert_not_called()
        self.assertNotIn("ALTSERVER_SCRIPT_UPDATED", os.environ)

    def test_can_be_turned_off(self):
        os.environ["ALTSERVER_SCRIPT_NO_UPDATE"] = "1"
        with patch.object(main.requests, "get") as get:
            main.SelfUpdate()
        get.assert_not_called()

    def test_git_checkout_is_left_to_git_pull(self):
        (self.root / ".git").mkdir()
        with patch.object(main.requests, "get") as get:
            main.SelfUpdate()
        get.assert_not_called()

    def test_u_option_installs_the_script_without_asking_and_asks_for_a_restart(self):
        with self.serve(NEW), patch.object(main, "CheckUpdate", return_value=False), \
                patch.object(main, "getAnswer") as answer, patch.object(main, "DownloadUpdates", return_value=False):
            self.assertTrue(main.Update())
        answer.assert_not_called()
        self.assertEqual(self.script.read_bytes(), NEW)
        self.assertEqual((self.root / "main.py.old").read_bytes(), OLD)
        # The main loop stops the background programs first, then restarts
        self.execv.assert_not_called()
        self.assertIn("restarting to use the new version", self.output.getvalue())

    def test_restart_starts_this_script_again_without_checking_again(self):
        main.RestartScript()
        self.execv.assert_called_once_with(sys.executable, [sys.executable, str(self.script)] + sys.argv[1:])
        self.assertEqual(os.environ.get("ALTSERVER_SCRIPT_UPDATED"), "1")

    def test_u_option_when_everything_is_current(self):
        with self.serve(OLD), patch.object(main, "CheckUpdate", return_value=False), \
                patch.object(main, "getAnswer") as answer:
            self.assertFalse(main.Update())
        answer.assert_not_called()
        self.assertIn("up to date", self.output.getvalue())

    def test_runs_before_anything_starts_in_the_background(self):
        calls = []
        with patch.object(main, "CheckNetworkConnection", return_value=True), \
                patch.object(main, "SelfUpdate", side_effect=lambda: calls.append("SelfUpdate")), \
                patch.object(main, "CheckResource", side_effect=lambda: calls.append("CheckResource") or (_ for _ in ()).throw(SystemExit)):
            with self.assertRaises(SystemExit):
                main.main()
        self.assertEqual(calls, ["SelfUpdate", "CheckResource"])


if __name__ == "__main__":
    unittest.main()
