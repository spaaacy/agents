#!/usr/bin/env python3
"""Read-only GitHub API calls for the hub's unattended agents: `gh api`, with the method fixed to GET.

`gh api` itself is refused in every read-only run (background.rules for Codex, the deny lists for Claude),
because nothing in a command prefix says whether a call reads or writes: one `-f` field turns it into a POST.
An agent that needed a read `gh pr`, `gh run` and `gh search` do not cover (which branches hold a commit, a
compare, a commit's checks, a file at a ref) had no way to make it, and said so in its answers (2026-12-16).

  python3 ~/.agents/hub/core/gh_get.py <api path> [--paginate] [--jq <expression>] [--accept <media type>]

  python3 ~/.agents/hub/core/gh_get.py repos/envoy-ai/envoyai-backend/compare/production...<sha> --jq .status
  python3 ~/.agents/hub/core/gh_get.py "repos/envoy-ai/envoyai-backend/commits/<sha>/check-runs?per_page=100" --jq '.check_runs[] | [.name, .conclusion]'

The path is a REST path on github.com, with its own `?query` when it needs one. Never GraphQL (every GraphQL
call is a POST, and a mutation looks like a query from here), never another host, never a request body.
Stdlib only, so any python3 runs it.
"""
from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Callable, Sequence

USAGE = "usage: gh_get.py <api path> [--paginate] [--jq <expression>] [--accept <media type>]"
TIMEOUT_SECONDS = 60
ACCEPT = re.compile(r"application/[\w.+-]+")


class Refused(ValueError):
    """A call this script will not make; the message says why."""


def command(args: Sequence[str]) -> list[str]:
    """The `gh api` command for these arguments, or Refused. Only what is listed here is ever passed on."""
    path: str | None = None
    extra: list[str] = []
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--paginate":
            extra.append("--paginate")
        elif arg in ("--jq", "-q"):
            if not rest:
                raise Refused(f"{arg} needs an expression")
            extra += ["--jq", rest.pop(0)]
        elif arg == "--accept":
            if not rest or not ACCEPT.fullmatch(rest[0]):
                raise Refused("--accept needs a media type such as application/vnd.github.diff")
            extra += ["-H", f"Accept: {rest.pop(0)}"]
        elif arg.startswith("-"):
            raise Refused(f"{arg} is not available here: this script only reads (--paginate, --jq, --accept)")
        elif path is not None:
            raise Refused("one API path at a time")
        else:
            path = arg
    if not path:
        raise Refused(USAGE)
    path = path.lstrip("/")
    if "://" in path or path.startswith("graphql") or any(c.isspace() for c in path):
        raise Refused("only a REST path on github.com, such as repos/<owner>/<repo>/commits/<sha> (no GraphQL, no URL)")
    return ["gh", "api", "--method", "GET", path, *extra]


def main(argv: Sequence[str] | None = None, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> int:
    try:
        cmd = command(sys.argv[1:] if argv is None else argv)
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 2
    try:
        result = run(cmd, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        print(f"GitHub did not answer within {TIMEOUT_SECONDS} seconds", file=sys.stderr)
        return 1
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
