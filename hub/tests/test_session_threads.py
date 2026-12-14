import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hub import __main__ as cli
from hub import mcp_server
from hub.core import session_threads
from hub.core.controls import SESSION_FOOTER, run_command
from hub.core.hub import Hub
from hub.core.store import Store


class FakeSlack:
    bot_name, bot_aliases, bot_user_id, bot_dm, connected, dm_as_user, error = "Dot", [], "UBOT", "D1", True, True, None

    def __init__(self):
        self.posts = []

    def dm_owner(self, text, thread_ts=None):
        self.posts.append(text)
        return f"70{len(self.posts)}.0"


def make_hub(root):
    hub = Hub({"owner": {"slack_user_id": "UOWNER"}, "plugins": {}, "agent": {"workdir": root, "repos": [root]}},
              state_dir=Path(root) / "state", with_slack=False)
    hub.slack = FakeSlack()
    return hub


class Store_(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "hub.sqlite3")

    def test_only_a_registered_thread_that_was_asked_about_recently_is_awaited(self):
        self.assertFalse(session_threads.awaited(self.store, "1.0", now=100))
        session_threads.mark_awaited(self.store, "1.0", now=100)
        self.assertFalse(session_threads.awaited(self.store, "1.0", now=100))  # no session started it
        session_threads.register(self.store, "1.0", session="s", cwd="/r", source="x", now=50)
        self.assertTrue(session_threads.awaited(self.store, "1.0", now=100 + session_threads.AWAIT_FRESH_SECONDS))
        self.assertFalse(session_threads.awaited(self.store, "1.0", now=101 + session_threads.AWAIT_FRESH_SECONDS))

    def test_replies_come_oldest_first_once_each_and_after_a_given_one(self):
        session_threads.hold(self.store, "1.0", "12.0", "second")
        session_threads.hold(self.store, "1.0", "11.0", "first")
        session_threads.hold(self.store, "1.0", "11.0", "first")
        self.assertEqual([r["text"] for r in session_threads.replies(self.store, "1.0")], ["first", "second"])
        self.assertEqual([r["text"] for r in session_threads.replies(self.store, "1.0", after="11.0")], ["second"])

    def test_resume_command_only_with_a_session_id(self):
        self.assertEqual(session_threads.resume_command({"session": "s1", "cwd": "/r"}), "cd /r && claude --resume s1")
        self.assertIsNone(session_threads.resume_command({"session": None}))
        self.assertIsNone(session_threads.origin_note(None))

    def test_origin_note_offers_the_vscode_link_with_the_command(self):
        note = session_threads.origin_note({"session": "s1", "cwd": "/r", "source": "claude-vscode in /r"})
        self.assertIn("[open in VS Code](http://127.0.0.1:8765/open/s1) or `cd /r && claude --resume s1`", note)


class Commands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hub = make_hub(self.tmp.name)

    def test_notify_from_a_session_records_its_thread_and_says_how_to_wait(self):
        answer = run_command(self.hub, ["notify", "--session", "abc", "--cwd", "/repo", "--from", "claude in ~/repo",
                                        "prod is quiet"])
        self.assertEqual(self.hub.slack.posts, [f"prod is quiet\n\n{SESSION_FOOTER}"])
        self.assertIn("thread 701.0", answer)
        self.assertIn("agents await-reply 701.0", answer)
        self.assertEqual(session_threads.owner(self.hub.store, "701.0"),
                         {"session": "abc", "cwd": "/repo", "source": "claude in ~/repo",
                          "at": session_threads.owner(self.hub.store, "701.0")["at"]})

    def test_plain_notify_is_unchanged(self):
        self.assertEqual(run_command(self.hub, ["notify", "hello", "there"]), "sent")
        self.assertEqual(self.hub.slack.posts, ["hello there"])
        self.assertIsNone(session_threads.owner(self.hub.store, "701.0"))

    def test_replies_marks_the_thread_awaited_and_hands_back_what_is_held(self):
        run_command(self.hub, ["notify", "--session", "abc", "question?"])
        session_threads.hold(self.hub.store, "701.0", "705.0", "yes")
        self.assertFalse(session_threads.awaited(self.hub.store, "701.0"))
        data = json.loads(run_command(self.hub, ["replies", "701.0"]))
        self.assertEqual(data, {"replies": [{"ts": "705.0", "text": "yes"}]})
        self.assertTrue(session_threads.awaited(self.hub.store, "701.0"))
        self.assertEqual(json.loads(run_command(self.hub, ["replies", "701.0", "--after", "705.0"])), {"replies": []})
        self.assertIn("error", json.loads(run_command(self.hub, ["replies", "999.0"])))


class AwaitReply(unittest.TestCase):
    def run_cli(self, answers, args, timeout=30):
        clock = iter(range(0, 10_000, 5))
        with mock.patch.object(cli, "send_command", side_effect=list(answers)) as send, \
                mock.patch("builtins.print") as printed:
            code = cli.await_reply({}, args + ["--timeout", str(timeout)], sleep=lambda s: None,
                                   clock=lambda: next(clock))
        return code, "\n".join(" ".join(map(str, c.args)) for c in printed.call_args_list), send

    def test_ends_with_his_reply_and_says_how_to_wait_for_the_next(self):
        answers = [json.dumps({"replies": []}), None, json.dumps({"replies": [{"ts": "9.5", "text": "ship it"}]})]
        code, out, send = self.run_cli(answers, ["9.0"])
        self.assertEqual(code, 0)
        self.assertIn("ship it", out)
        self.assertIn("agents await-reply 9.0 --after 9.5", out)
        send.assert_called_with({}, ["replies", "9.0"])

    def test_times_out_and_a_thread_no_session_started_is_an_error(self):
        code, out, _ = self.run_cli([json.dumps({"replies": []})] * 20, ["9.0"], timeout=20)
        self.assertEqual(code, 3)
        self.assertIn("no reply in thread 9.0", out)
        code, out, _ = self.run_cli([json.dumps({"error": "no session started thread 9.0"})], ["9.0"])
        self.assertEqual(code, 1)
        self.assertIn("no session started", out)


class McpTool(unittest.TestCase):
    def test_slack_me_names_the_calling_claude_session(self):
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_SESSION_ID": "sess-1"}), \
                mock.patch.object(mcp_server, "hub_command", return_value="sent") as command:
            mcp_server.Server().call("slack_me", {"text": "hi"})
        words = command.call_args.args[0]
        self.assertEqual(words[:3], ["notify", "--session", "sess-1"])
        self.assertEqual(words[-1], "hi")

    def test_without_a_session_id_it_is_a_plain_message(self):
        with mock.patch.dict("os.environ", {}, clear=True), \
                mock.patch.object(mcp_server, "hub_command", return_value="sent") as command:
            mcp_server.Server().call("slack_me", {"text": "hi"})
        self.assertEqual(command.call_args.args[0], ["notify", "hi"])


if __name__ == "__main__":
    unittest.main()
