#!/usr/bin/env python3
"""Prompt guard: no change to what envoyai-backend's agents read without Aakif's approval.

Why: prompt text is product behaviour, like a table or a screen (raised 2026-12-04, ENG-2782), and the
smallest change that works is usually the right one. `Working style` in ~/.agents/AGENTS.md says how a
prompt change is proposed; this is the backstop for an agent that forgot to ask.

What counts: the prompt goldens (tests/suite/prompts/golden/). Every change to a prompt section, a field
description the model reads or the rendered load data moves one of them, and CI fails a change that does
not regenerate them, so the goldens are the one place a prompt change always shows. Prompts no golden
pins (voice, until ENG-2087) are covered by the rule alone.

One script, three entry points, the shape of schema-guard.py (whose helpers it reuses):
- PreToolUse (no argument). Refuses a shell `git commit` or `git push` in an envoyai-backend checkout
  whose branch changes the goldens against origin/development in a way Aakif has not approved (a commit
  reads the whole worktree, untracked files included; a push reads what is committed), and any write to
  the approvals folder: an agent never approves for him.
- PostToolUse on the question tool (`--record`): a question headed "Prompt" that he answered with an
  option whose label starts with "Approve" grants one approval to the branch its `branch:` line names
  (the option's preview, else its description, else the question text), provided the same text carries a
  `results:` section. The agent writes and measures the change before asking (2026-12-18), so he approves
  measured results, never text alone.
- UserPromptSubmit (`--prompt`): him typing "approve prompt" grants one to the newest refused branch.

An approval covers one prompt change: the next commit or push whose golden change is new takes it, and
the change it took stays approved (a rebase keeps it: the fingerprint is the branch's own changed lines,
not where they sit). A later change to the prompt on the same branch is a new change and needs its own.
An approval nobody has used is good for a day, and a branch holds one at a time: a second yes before the
first is used replaces it. Counted without a limit, approvals piled up (2026-12-18: 45 unused across 12
branches, from questions asked per step), and each one would have let a later change through unasked.
Anything it cannot read is let through, as schema-guard does.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

GOLDENS = "tests/suite/prompts/golden"
STATE = Path(os.environ.get("PROMPT_GUARD_STATE", Path.home() / ".agents/state/prompt-approvals"))
PENDING = STATE / "pending.json"
PENDING_FOR = 24 * 3600
APPROVAL_FOR = 24 * 3600  # how long an approval nobody has used still counts
FOLDER = "prompt-approvals"

_spec = importlib.util.spec_from_file_location("schema_guard", Path(__file__).resolve().parent / "schema-guard.py")
sg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sg)


# --------------------------------------------------------------------------- what the branch changes


def golden_change(top: str, whole_worktree: bool) -> tuple[str, list[str]] | None:
    """(fingerprint, files) of the branch's own golden changes against origin/development, or None."""
    base = sg.comparison_base(top, whole_worktree)
    if not base:
        return None
    args = ["diff", "--no-color", "--no-ext-diff", "-U0", base]
    if not whole_worktree:
        args.append("HEAD")
    diff = sg.git(top, *args, "--", GOLDENS)
    if diff is None:
        return None
    lines: dict[str, list[str]] = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            current = line.split(" b/", 1)[-1]
            lines.setdefault(current, [])
        elif current and line[:1] in "+-" and not line.startswith(("+++", "---")):
            lines[current].append(line)
    if whole_worktree:
        for name in (sg.git(top, "ls-files", "--others", "--exclude-standard", "--", GOLDENS) or "").split():
            try:
                text = (Path(top) / name).read_text()
            except OSError:
                continue
            lines[name] = [f"+{line}" for line in text.splitlines()]
    lines = {name: changed for name, changed in lines.items() if changed}
    if not lines:
        return None
    digest = hashlib.sha256(json.dumps(sorted(lines.items())).encode()).hexdigest()
    return digest, sorted(lines)


# --------------------------------------------------------------------------- his approvals


def approval_file(repo: str, branch: str) -> Path:
    return STATE / repo / (re.sub(r"[^A-Za-z0-9._-]+", "_", branch) + ".json")


def load(repo: str, branch: str) -> dict:
    try:
        data = json.loads(approval_file(repo, branch).read_text())
    except (OSError, ValueError):
        data = {}
    data.setdefault("tokens", 0)
    data.setdefault("approved", [])
    data.setdefault("granted", [])
    return data


def save(repo: str, branch: str, data: dict) -> None:
    path = approval_file(repo, branch)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def grant(repo: str, branch: str, via: str, session: str | None) -> None:
    data = load(repo, branch)
    data["tokens"] = 1  # one unused approval at a time, never a pile
    data["granted"].append({"at": time.time(), "via": via, "session": session})
    save(repo, branch, data)


def unused(data: dict) -> bool:
    """True while the branch holds an approval nobody has used: its newest one, for a day after he gave it.

    Files from before 2026-12-18 can hold a count above one; they are read the same way, so an old pile
    counts for nothing and a pile whose newest approval is under a day old counts once.
    """
    if data["tokens"] < 1 or not data["granted"]:
        return False
    try:
        given = float(data["granted"][-1].get("at") or 0)
    except (AttributeError, TypeError, ValueError):
        return False
    return time.time() - given <= APPROVAL_FOR


def take(repo: str, branch: str, fingerprint: str, files: list[str]) -> bool:
    """True when this golden change is approved: already, or by an approval it takes now."""
    data = load(repo, branch)
    if any(item.get("fingerprint") == fingerprint for item in data["approved"]):
        return True
    if not unused(data):
        return False
    data["tokens"] = 0
    data["approved"].append({"fingerprint": fingerprint, "files": files, "at": time.time()})
    try:
        save(repo, branch, data)
    except OSError:
        pass
    return True


# --------------------------------------------------------------------------- PreToolUse


def refuse(repo: str, branch: str, files: list[str], cwd: str | None) -> int:
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        PENDING.write_text(json.dumps({"repo": repo, "branch": branch, "files": files, "at": time.time(),
                                       "cwd": cwd}, indent=2) + "\n")
    except OSError:
        pass
    return sg.deny(
        f"Blocked by ~/.agents/hooks/prompt-guard.py: branch {branch} ({repo}) changes what an agent's model "
        f"reads ({', '.join(files)}) and Aakif has not approved this change. A prompt change is committed only "
        "with his approval of the exact text and its measured results (`Working style` in ~/.agents/AGENTS.md): "
        "failing evals first, committed before the prompt is touched; then you try the smallest changes "
        "yourself, measure each with independent runs (never one batch), and keep only what clears the bar. "
        "Then ask him once with your structured question tool (AskUserQuestion in Claude Code, "
        "request_user_input in Codex), never a typed phrase or a status update. Header \"Prompt\"; the question "
        "says what the agent gets wrong today and what changed; options: one labelled \"Approve\" whose preview "
        f"starts with the line `branch: {branch}`, then the exact text being added or changed, then a "
        "`results:` section with the measured before and after (target scenarios, guards and neighbours, with "
        "trial counts) and the steps tried and dropped (in request_user_input, whose options have no preview, "
        "all of that goes at the end of the question text), and one that leaves the prompt as it is. An "
        "approval without `results:` is not recorded. One approval covers one change, lapses if it is not "
        "used within a day, and a second one before the first is used replaces it: commit the change he "
        "approved, then ask again for the next. Retry once he has approved. If the golden change came from "
        "development rather than this branch, run "
        "`git fetch origin development` and retry. A run with nobody to ask stops here and reports what it "
        "would change, with its results."
    )


def writes_approvals(cmd: str) -> bool:
    if FOLDER not in cmd:
        return False
    toks = sg.shell.tokens(sg.shell.strip_heredocs(cmd))
    if toks is None:
        return True
    for seg in sg.shell.segments(toks):
        if not any(FOLDER in t for t in seg):
            continue
        i = 0
        while i < len(seg) and os.path.basename(seg[i]) in sg.shell.WRAPPERS:
            i += 1
        prog = os.path.basename(seg[i]) if i < len(seg) else ""
        redirected = any(tok in {">", ">>"} and j + 1 < len(seg) and FOLDER in seg[j + 1]
                         for j, tok in enumerate(seg))
        if prog not in sg.READ_ONLY or redirected:
            return True
    return False


OWN_FOLDER = ("Blocked by ~/.agents/hooks/prompt-guard.py: the prompt approvals folder records Aakif's own "
              "answers and is written only by the hook. Ask him instead (see `Working style` in "
              "~/.agents/AGENTS.md).")


def check_shell(event: dict, cmd: str) -> int:
    if writes_approvals(cmd):
        return sg.deny(OWN_FOLDER)
    if "git" not in cmd or not re.search(r"\b(commit|push)\b", cmd):
        return 0
    cwd = event.get("cwd") or os.getcwd()
    for where, sub in sg.git_targets(cmd, cwd):
        found = sg.checkout_of(where)
        if not found:
            continue
        top, repo, branch = found
        change = golden_change(top, whole_worktree=sub == "commit")
        if change is None:
            continue
        fingerprint, files = change
        if not take(repo, branch, fingerprint, files):
            return refuse(repo, branch, files, top)
    return 0


def pre_tool_use(event: dict) -> int:
    tin = event.get("tool_input")
    if not isinstance(tin, dict):
        return 0
    if event.get("tool_name") in {"Write", "Edit", "MultiEdit"}:
        path = tin.get("file_path") or tin.get("path")
        if isinstance(path, str) and Path(path).expanduser().resolve().is_relative_to(STATE.resolve()):
            return sg.deny(OWN_FOLDER)
        return 0
    cmd = sg.shell.command_of(event)
    return check_shell(event, cmd) if cmd else 0


# --------------------------------------------------------------------------- recording his answer


def _branch_of(text: str) -> tuple[str | None, str]:
    branch = re.search(r"^\s*branch:\s*(\S+)", text, re.M)
    repo = re.search(r"^\s*repo:\s*(\S+)", text, re.M)
    return (branch.group(1) if branch else None), (repo.group(1) if repo else sg.REPO)


def _has_results(text: str) -> bool:
    """A `results:` line with something measured after it, on the same line or the lines below."""
    found = re.search(r"^\s*results:(.*)$", text, re.M | re.I | re.S)
    return bool(found and found.group(1).strip())


def record_question(event: dict) -> int:
    tin = event.get("tool_input") or {}
    if isinstance(tin, str):
        try:
            tin = json.loads(tin)
        except ValueError:
            return 0
    questions = [q for q in tin.get("questions") or []
                 if isinstance(q, dict) and str(q.get("header", "")).strip().lower() == "prompt"]
    if not questions:
        return 0
    answers = sg._answers(event)
    notes = []
    for q in questions:
        label = answers.get(str(q.get("question", ""))) or answers.get(str(q.get("id", "")))
        if not label:
            notes.append("Could not read Aakif's answer to the prompt question, so nothing was recorded.")
            continue
        if not label.strip().lower().startswith("approve"):
            notes.append("Aakif did not approve that prompt change: leave the prompt as it is.")
            continue
        option = next((o for o in q.get("options") or []
                       if isinstance(o, dict) and str(o.get("label", "")).strip() == label.strip()), {})
        branch, repo, carrier = None, sg.REPO, ""
        for text in (option.get("preview"), option.get("description"), q.get("question")):
            if text:
                branch, repo = _branch_of(str(text))
                if branch:
                    carrier = str(text)
                    break
        if not branch:
            notes.append("No `branch:` line in the Approve option's preview or the question, so nothing was "
                         "recorded.")
            continue
        if not _has_results(carrier):
            notes.append("No `results:` section beside the `branch:` line, so nothing was recorded: he approves "
                         "measured results, not text alone. Measure the change and ask again with the numbers.")
            continue
        grant(repo, branch, str(event.get("tool_name") or "question"), event.get("session_id"))
        notes.append(f"Recorded Aakif's approval of one prompt change on {branch}: it covers the next prompt "
                     "change committed there, and lapses if none is committed within a day.")
    return sg.context("PostToolUse", " ".join(notes)) if notes else 0


def record_prompt(event: dict) -> int:
    prompt = str(event.get("prompt") or event.get("user_prompt") or "")
    if not re.match(r"\s*approve\s+prompt\b", prompt, re.I):
        return 0
    try:
        pending = json.loads(PENDING.read_text())
    except (OSError, ValueError):
        pending = None
    if not pending or time.time() - pending.get("at", 0) > PENDING_FOR:
        return sg.context("UserPromptSubmit", "Aakif typed \"approve prompt\", but no prompt change was blocked "
                          "in the last day: nothing was recorded.")
    grant(pending["repo"], pending["branch"], "prompt", event.get("session_id"))
    PENDING.unlink(missing_ok=True)
    return sg.context("UserPromptSubmit", f"Recorded Aakif's approval of one prompt change on {pending['branch']} "
                      f"({', '.join(pending.get('files') or [])}).")


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(event, dict):
        return 0
    try:
        if mode == "--record":
            return record_question(event)
        if mode == "--prompt":
            return record_prompt(event)
        return pre_tool_use(event)
    except Exception:  # noqa: BLE001 - a guard that crashes must never block the session
        return 0


if __name__ == "__main__":
    sys.exit(main())
