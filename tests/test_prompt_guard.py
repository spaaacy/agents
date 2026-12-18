import importlib.util
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "hooks/prompt-guard.py"

spec = importlib.util.spec_from_file_location("prompt_guard", SCRIPT)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

BRANCH = "aakif/eng-1-thing"
GOLDEN = "tests/suite/prompts/golden/email.analysis.txt"


class Repo(unittest.TestCase):
    """A throwaway envoyai-backend checkout on a feature branch, with origin/development behind it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.repo, state = root / "envoyai-backend", root / "prompt-approvals"
        patcher = mock.patch.multiple(guard, STATE=state, PENDING=state / "pending.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo.mkdir()
        self.git("init", "-q", "-b", "development")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("remote", "add", "origin", "https://github.com/envoy-ai/envoyai-backend.git")
        self.golden = self.repo / GOLDEN
        self.golden.parent.mkdir(parents=True)
        self.golden.write_text("RATE HANDLING:\n- A carrier naming a specific number is making a BID.\n")
        (self.repo / "app.py").write_text("x = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/development", "HEAD")
        self.git("checkout", "-qb", BRANCH)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def pre(self, event):
        with mock.patch("sys.stdout") as out:
            guard.pre_tool_use(event)
        printed = "".join(c.args[0] for c in out.write.call_args_list)
        return json.loads(printed)["hookSpecificOutput"]["permissionDecisionReason"] if printed else None

    def commit(self):
        return self.pre({"tool_name": "Bash", "cwd": "/",
                         "tool_input": {"command": f"cd {self.repo} && git add . && git commit -m wip"}})

    def push(self):
        return self.pre({"tool_name": "Bash", "cwd": str(self.repo), "tool_input": {"command": "git push"}})

    def answer(self, label, preview=f"branch: {BRANCH}\n\n- A carrier proposing a specific number is a BID.\n\n"
               "results:\n- in_bid_001: 1/5 -> 5/5\n- guards: 5/5 -> 5/5"):
        question = "Approve this prompt change?"
        event = {"tool_name": "AskUserQuestion", "session_id": "s",
                 "tool_input": {"questions": [{"question": question, "header": "Prompt", "multiSelect": False,
                                               "options": [{"label": "Approve", "description": "d",
                                                            "preview": preview},
                                                           {"label": "Leave it", "description": "d"}]}]},
                 "tool_response": {"answers": {question: label}}}
        with mock.patch("sys.stdout") as out:
            guard.record_question(event)
        return "".join(c.args[0] for c in out.write.call_args_list)

    def change_golden(self, text):
        self.golden.write_text(self.golden.read_text().replace("naming", text))

    def test_a_branch_without_golden_changes_commits_freely(self):
        (self.repo / "app.py").write_text("x = 2\n")
        self.assertIsNone(self.commit())

    def test_a_golden_change_is_refused_until_approved(self):
        self.change_golden("proposing")
        reason = self.commit()
        self.assertIn(BRANCH, reason)
        self.assertIn(GOLDEN, reason)
        self.assertIn('"Prompt"', reason)
        self.assertEqual(json.loads(guard.PENDING.read_text())["branch"], BRANCH)
        self.assertIn("Recorded", self.answer("Approve"))
        self.assertIsNone(self.commit())

    def test_the_approved_change_stays_approved_through_commit_and_push(self):
        self.change_golden("proposing")
        self.answer("Approve")
        self.assertIsNone(self.commit())
        self.git("add", ".")
        self.git("commit", "-qm", "wip")
        self.assertIsNone(self.push())
        self.assertIsNone(self.commit())

    def test_a_rebase_keeps_the_approval(self):
        self.change_golden("proposing")
        self.answer("Approve")
        self.assertIsNone(self.commit())
        self.git("add", ".")
        self.git("commit", "-qm", "wip")
        self.git("checkout", "-q", "development")
        self.golden.write_text("SECTION ADDED ON DEVELOPMENT\n\n" + self.golden.read_text())
        self.git("commit", "-qam", "development moves on")
        self.git("update-ref", "refs/remotes/origin/development", "HEAD")
        self.git("checkout", "-q", BRANCH)
        self.git("rebase", "-q", "origin/development")
        self.assertIsNone(self.push())

    def test_each_step_needs_its_own_approval(self):
        self.change_golden("proposing")
        self.answer("Approve")
        self.assertIsNone(self.commit())
        self.git("add", ".")
        self.git("commit", "-qm", "step 1")
        self.golden.write_text(self.golden.read_text() + "- A number repeated from our posting is not an offer.\n")
        self.assertIn(GOLDEN, self.commit())
        self.answer("Approve")
        self.assertIsNone(self.commit())

    def second_change(self):
        self.git("add", ".")
        self.git("commit", "-qm", "step 1")
        self.golden.write_text(self.golden.read_text() + "- A number repeated from our posting is not an offer.\n")

    def test_approvals_do_not_pile_up(self):
        """Three yeses before one commit are one approval: the change after it still has to be asked."""
        self.change_golden("proposing")
        for _ in range(3):
            self.answer("Approve")
        self.assertIsNone(self.commit())
        self.second_change()
        self.assertIn(GOLDEN, self.commit())

    def test_an_unused_approval_lapses_after_a_day(self):
        self.change_golden("proposing")
        self.answer("Approve")
        late = time.time() + guard.APPROVAL_FOR + 60
        with mock.patch.object(guard.time, "time", return_value=late):
            self.assertIn(GOLDEN, self.commit())

    def test_an_approval_still_counts_later_the_same_day(self):
        self.change_golden("proposing")
        self.answer("Approve")
        with mock.patch.object(guard.time, "time", return_value=time.time() + guard.APPROVAL_FOR - 3600):
            self.assertIsNone(self.commit())

    def test_a_used_approval_outlives_the_day(self):
        """The day is for using an approval; the change it was used on stays approved."""
        self.change_golden("proposing")
        self.answer("Approve")
        self.assertIsNone(self.commit())
        with mock.patch.object(guard.time, "time", return_value=time.time() + 30 * guard.APPROVAL_FOR):
            self.assertIsNone(self.commit())
            self.assertIsNone(self.push())

    def test_an_old_pile_of_approvals_lets_nothing_through(self):
        """Files written before 2026-12-18 hold a count of unused approvals, however old."""
        self.change_golden("proposing")
        old = {"at": time.time() - 3 * 24 * 3600, "via": "AskUserQuestion", "session": "s"}
        guard.save("envoyai-backend", BRANCH, {"tokens": 11, "approved": [], "granted": [dict(old) for _ in range(11)]})
        self.assertIn(GOLDEN, self.commit())

    def test_a_pile_with_a_fresh_approval_covers_one_change(self):
        self.change_golden("proposing")
        fresh = {"at": time.time() - 3600, "via": "AskUserQuestion", "session": "s"}
        guard.save("envoyai-backend", BRANCH, {"tokens": 6, "approved": [], "granted": [dict(fresh) for _ in range(6)]})
        self.assertIsNone(self.commit())
        self.second_change()
        self.assertIn(GOLDEN, self.commit())

    def test_a_no_records_nothing(self):
        self.change_golden("proposing")
        self.assertIn("did not approve", self.answer("Leave it"))
        self.assertIsNotNone(self.commit())

    def test_an_approval_without_a_branch_line_records_nothing(self):
        self.change_golden("proposing")
        self.assertIn("nothing was recorded", self.answer("Approve", preview="the new text"))
        self.assertIsNotNone(self.commit())

    def test_an_approval_without_measured_results_records_nothing(self):
        self.change_golden("proposing")
        for preview in (f"branch: {BRANCH}\n\nthe new text", f"branch: {BRANCH}\n\nthe new text\n\nresults:\n"):
            self.assertIn("No `results:` section", self.answer("Approve", preview=preview))
        self.assertIsNotNone(self.commit())

    def test_results_on_the_same_line_count(self):
        self.change_golden("proposing")
        self.assertIn("Recorded", self.answer("Approve", preview=f"branch: {BRANCH}\n\ntext\nresults: 5/5, was 1/5"))
        self.assertIsNone(self.commit())

    def test_an_approval_for_another_branch_does_not_count(self):
        self.change_golden("proposing")
        self.answer("Approve", preview="branch: aakif/eng-2-other\n\ntext\n\nresults: 5/5")
        self.assertIsNotNone(self.commit())

    def test_an_untracked_golden_counts(self):
        (self.repo / "tests/suite/prompts/golden/email.reply.txt").write_text("new prompt\n")
        self.assertIn("email.reply.txt", self.commit())

    def test_his_typed_shortcut(self):
        self.change_golden("proposing")
        self.assertIsNotNone(self.commit())
        with mock.patch("sys.stdout"):
            guard.record_prompt({"prompt": "approve prompt", "session_id": "s"})
        self.assertIsNone(self.commit())

    def test_agents_never_write_the_approvals(self):
        self.assertIn("written only by the hook", self.pre({"tool_name": "Bash", "cwd": "/", "tool_input": {
            "command": f"echo '{{}}' > {guard.STATE}/envoyai-backend/x.json"}}))
        self.assertIn("written only by the hook", self.pre({"tool_name": "Write", "tool_input": {
            "file_path": str(guard.STATE / "envoyai-backend/x.json"), "content": "{}"}}))
        self.assertIsNone(self.pre({"tool_name": "Bash", "cwd": "/", "tool_input": {
            "command": f"cat {guard.STATE}/envoyai-backend/x.json"}}))


if __name__ == "__main__":
    unittest.main()
