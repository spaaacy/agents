"""Threads a Claude or Codex session started in the bot's DM with slack_me, and Aakif's replies in them.

slack_me posts the session's message in the bot's DM and records which session sent it (its id, its folder, the
client). A session that wants his answer runs `agents await-reply <thread>` in the background: that command asks
the hub for replies every few seconds, which marks the thread as awaited, and it ends with his reply, so the session
wakes with it (a background command finishing is what wakes an idle session).

While a thread is awaited, slack_ask leaves his replies there to the session: it holds each one here and reacts 👀 so
he can see it was taken, instead of starting an agent of its own. When nobody is waiting (the session ended, timed
out, or never asked), slack_ask answers as before, told that a session started the thread and how to resume it.

Everything is kept in the hub's key-value store under one scope; nothing is deleted, the same as the job store.
"""
from __future__ import annotations

import time
from typing import Any

from . import agent

SCOPE = "session_threads"
# How long after the waiting command last asked a thread still counts as awaited. The command asks every few
# seconds, so this only has to outlast a slow poll or a hub restart.
AWAIT_FRESH_SECONDS = 90
MAX_HELD = 50


def register(store: Any, thread_ts: str, *, session: str | None, cwd: str | None, source: str | None,
             now: float | None = None) -> None:
    store.set_value(SCOPE, f"thread:{thread_ts}", {
        "session": session or None, "cwd": cwd or None, "source": source or None,
        "at": time.time() if now is None else now,
    })


def owner(store: Any, thread_ts: str | None) -> dict[str, Any] | None:
    """The session that started this thread, or None when no session did."""
    if not thread_ts:
        return None
    value = store.get_value(SCOPE, f"thread:{thread_ts}")
    return value if isinstance(value, dict) else None


def mark_awaited(store: Any, thread_ts: str, now: float | None = None) -> None:
    store.set_value(SCOPE, f"awaited:{thread_ts}", time.time() if now is None else now)


def awaited(store: Any, thread_ts: str | None, now: float | None = None) -> bool:
    """Whether a session is waiting for his reply in this thread right now."""
    if not thread_ts or owner(store, thread_ts) is None:
        return False
    last = store.get_value(SCOPE, f"awaited:{thread_ts}")
    now = time.time() if now is None else now
    return isinstance(last, (int, float)) and now - last <= AWAIT_FRESH_SECONDS


def hold(store: Any, thread_ts: str, ts: str, text: str) -> None:
    """Keep one of his replies for the waiting session (a redelivered event is kept once)."""
    held = replies(store, thread_ts)
    if any(reply["ts"] == ts for reply in held):
        return
    held.append({"ts": ts, "text": text})
    store.set_value(SCOPE, f"replies:{thread_ts}", held[-MAX_HELD:])


def replies(store: Any, thread_ts: str, after: str | None = None) -> list[dict[str, str]]:
    """His held replies in this thread, oldest first; with ``after``, only those posted after that ts."""
    held = store.get_value(SCOPE, f"replies:{thread_ts}") or []
    held = [reply for reply in held if isinstance(reply, dict) and reply.get("ts")]
    if after:
        held = [reply for reply in held if float(reply["ts"]) > float(after)]
    return sorted(held, key=lambda reply: float(reply["ts"]))


def resume_command(info: dict[str, Any] | None) -> str | None:
    """The command that continues the session on the laptop, when its id is known."""
    if not info or not info.get("session"):
        return None
    where = f"cd {info['cwd']} && " if info.get("cwd") else ""
    return f"{where}claude --resume {info['session']}"


def origin_note(info: dict[str, Any] | None) -> str | None:
    """What slack_ask tells its agent about a thread a session started and that nobody is waiting on."""
    if not info:
        return None
    where = info.get("source") or "a Claude or Codex session on this Mac"
    note = (f"The message that starts this thread was posted by {where}, not by you, through the slack_me tool. "
            "That session is not listening for replies right now, so you are answering in its place from what you "
            "can see: do not pretend to know what it was doing beyond the thread.")
    command = resume_command(info)
    if command:
        note += (" If continuing in that session would help, end your answer with this, as written: "
                 f"{agent.pickup(info.get('session'), command)}")
    return note
