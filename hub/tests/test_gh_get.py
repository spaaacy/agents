import subprocess
import unittest
from unittest import mock

from hub.core import gh_get


class Command(unittest.TestCase):
    def test_a_path_becomes_a_get_and_nothing_else(self):
        self.assertEqual(gh_get.command(["repos/envoy-ai/envoyai-backend/commits/abc"]),
                         ["gh", "api", "--method", "GET", "repos/envoy-ai/envoyai-backend/commits/abc"])
        self.assertEqual(gh_get.command(["/repos/o/r/compare/a...b?per_page=5", "--paginate", "--jq", ".status"]),
                         ["gh", "api", "--method", "GET", "repos/o/r/compare/a...b?per_page=5", "--paginate", "--jq", ".status"])
        self.assertEqual(gh_get.command(["repos/o/r/pulls/1", "--accept", "application/vnd.github.diff"])[-2:],
                         ["-H", "Accept: application/vnd.github.diff"])

    def test_anything_that_could_write_is_refused(self):
        for args in (["repos/o/r/issues", "-f", "title=x"], ["repos/o/r/issues", "-F", "body=@file"],
                     ["-X", "POST", "repos/o/r/issues"], ["repos/o/r/issues", "--method", "DELETE"],
                     ["repos/o/r/issues", "--input", "body.json"], ["repos/o/r", "-XPATCH"],
                     ["repos/o/r", "--hostname", "evil.example"], ["repos/o/r", "-H", "X-Thing: 1"]):
            with self.assertRaises(gh_get.Refused, msg=args):
                gh_get.command(args)

    def test_graphql_other_hosts_and_two_paths_are_refused(self):
        for args in (["graphql"], ["/graphql"], ["https://api.github.com/user"], ["https://example.com/x"],
                     ["repos/o/r", "repos/o/s"], ["repos/o/r x"], [], ["--jq"], ["repos/o/r", "--accept", "text/html; x"]):
            with self.assertRaises(gh_get.Refused, msg=args):
                gh_get.command(args)


class Main(unittest.TestCase):
    def test_output_and_exit_code_pass_through(self):
        done = subprocess.CompletedProcess([], 1, stdout="{}", stderr="gh: Not Found (HTTP 404)")
        run = mock.Mock(return_value=done)
        with mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            self.assertEqual(gh_get.main(["repos/o/r"], run), 1)
        out.write.assert_called_once_with("{}")
        err.write.assert_called_once_with("gh: Not Found (HTTP 404)")
        self.assertEqual(run.call_args.args[0][:4], ["gh", "api", "--method", "GET"])

    def test_a_refused_call_runs_nothing(self):
        run = mock.Mock()
        with mock.patch("sys.stderr"):
            self.assertEqual(gh_get.main(["repos/o/r", "-f", "x=1"], run), 2)
        run.assert_not_called()

    def test_the_slack_bot_may_run_it_and_is_told_about_it(self):
        import json
        from pathlib import Path

        from hub.plugins.slack_ask import plugin as sa
        from hub.plugins.slack_ask.prompts import system_prompt
        allowed = json.loads((Path(sa.__file__).parent / "config.json").read_text())["allowed_tools"]
        self.assertIn("Bash(python3 ~/.agents/hub/core/gh_get.py *)", allowed)
        for engine_name in ("claude", "codex"):
            self.assertIn("gh_get.py <api path>", system_prompt(engine_name))
        rules = (Path(gh_get.__file__).parent / "background.rules").read_text()
        self.assertIn("gh_get.py", rules)


if __name__ == "__main__":
    unittest.main()
