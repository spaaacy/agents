#!/usr/bin/env python3
"""Which agent the background tools run on, Codex or Claude, and the locked-down Codex setup they share.

Every plugin of the agents hub (~/.agents/hub) reads the choice before every run, so switching takes effect on the next request with
no restart:

  agents-engine                       print the current choice
  agents-engine codex                 switch all three to Codex (model and effort kept)
  agents-engine codex --model gpt-6.1-sol --effort medium
  agents-engine claude                switch all three to Claude
  agents-engine reviews codex --model astra --effort xhigh   PR reviews only (their own setting)

The choice lives in ~/.agents/state/engine.json (not in git). With no file the
tools run on Codex, gpt-6.1-sol at medium effort.

Codex runs unattended from its own home, ~/.agents/state/codex-home, rebuilt
before each run: it shares the login (auth.json) and the session store with
~/.codex, so `codex resume <id>` works from the laptop, but none of the
interactive config. In that home every file is read-only, the network is on
(gh and Datadog need it), nothing is ever approved, and background.rules
refuses the commands that write somewhere else (git push, gh api, PR and issue
writes, az). The interactive config's own rules, which allow git push and
commit, are not loaded there.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
import os
import shutil
import sys
import threading
import tomllib
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
STATE = Path.home() / ".agents" / "state"
CHOICE_FILE = STATE / "engine.json"
REVIEW_CHOICE_FILE = STATE / "engine-reviews.json"  # PR reviews have a setting of their own
CODEX_HOME = STATE / "codex-home"          # read-only runs
ACT_CODEX_HOME = STATE / "codex-home-act"  # runs Aakif approved with a button: may write where allowed
USER_CODEX_HOME = Path(os.environ.get("CODEX_HOME_INTERACTIVE", Path.home() / ".codex"))
RULES_FILE = HERE / "background.rules"
ACT_RULES_FILE = HERE / "act.rules"
# An approved Claude run's settings; its hooks are also the one list of guards an approved Codex run loads.
ACT_CLAUDE_SETTINGS = HERE / "act-claude-settings.json"
AGENTS_MD = Path.home() / ".agents" / "AGENTS.md"
CODEX = os.environ.get("CODEX_BIN", str(Path.home() / ".local" / "bin" / "codex"))
CLAUDE = os.environ.get("CLAUDE_BIN", str(Path.home() / ".local" / "bin" / "claude"))

ENGINES = ("codex", "claude")
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")  # every level either CLI knows
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")      # `claude --effort`
DEFAULT: dict[str, Any] = {
    "engine": "codex",
    "codex": {"model": "gpt-6.1-sol", "effort": "medium"},
    "claude": {"model": None, "effort": None},  # None: the CLI's own default
}
# Settings of their own, switched the same way with the scope word first (`agents model reviews astra`,
# `!effort reviews xhigh`). "all" is every plugin's; "reviews" is the PR reviewer's, which defaults to
# what reviews ran on before the hub: the frontier model at extra-high effort.
SCOPES = ("all", "reviews")
SCOPE_LABELS = {"all": "agents", "reviews": "PR reviews"}
SCOPE_DEFAULTS: dict[str, dict[str, Any]] = {
    "all": DEFAULT,
    "reviews": {"engine": "codex", "codex": {"model": "gpt-6-astra", "effort": "xhigh"},
                "claude": {"model": None, "effort": None}},
}
SCOPE_WORDS = {"reviews": "reviews", "review": "reviews", "pr-reviews": "reviews", "pr_review": "reviews"}
# Claude Code takes an alias for the newest of a family or a full model id (`claude --help`).
CLAUDE_MODELS = [("fable", "Fable (newest)"), ("opus", "Opus (newest)"), ("sonnet", "Sonnet (newest)"),
                 ("haiku", "Haiku (newest)"), ("claude-fable-5-2", "Fable 5.2"), ("claude-opus-5-5", "Opus 5.5"),
                 ("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-haiku-5-5", "Haiku 5.5")]
# When Codex's model list can't be read (it is cached by the Codex CLI in ~/.codex/models_cache.json).
CODEX_FALLBACK_MODELS = [("gpt-6.1-sol", "GPT-6.1-Sol"), ("gpt-6-astra", "GPT-6-Astra"), ("gpt-6-sol", "GPT-6-Sol")]


@dataclass(frozen=True)
class Model:
    engine: str
    slug: str
    label: str
    efforts: tuple[str, ...]
    default_effort: str | None

    def to_dict(self) -> dict[str, Any]:
        return {"engine": self.engine, "slug": self.slug, "label": self.label, "efforts": list(self.efforts),
                "default_effort": self.default_effort}


# Linear's read tools; its write tools stay off in unattended runs.
LINEAR_READ_TOOLS = [
    "get_issue", "list_issues", "list_comments", "get_project", "list_projects", "get_document",
    "list_documents", "get_milestone", "list_milestones", "list_cycles", "get_user", "list_users",
    "get_team", "list_teams", "list_issue_statuses", "list_issue_labels", "get_attachment",
    "extract_images", "get_status_updates",
]
# Linear's writes an approved run may make: tickets and comments (the AGENTS.md rules on tickets still apply).
LINEAR_WRITE_TOOLS = ["save_issue", "save_comment"]
# MCP tools an unattended run may call without asking (nobody is there to approve one). All are reads.
APPROVED_MCP_TOOLS = {
    "pg-readonly": ["connection_info", "describe_table", "find_entity", "list_tables", "run_sql",
                    "schema_overview", "search_columns"],
    "context7": ["resolve-library-id", "query-docs"],
    "linear": LINEAR_READ_TOOLS,
}
# Servers whose every tool is a read, approved whole: Datadog's MCP write access is off for the org.
READ_ONLY_MCP_SERVERS = {"datadog"}
# Files no unattended run needs to read, hidden even from reads.
HIDDEN_PATHS = [Path.home() / ".ssh"]


# --------------------------------------------------------------------------- the models


def models(name: str) -> list[Model]:
    """What ``name`` can run, newest first: Codex's list as its CLI caches it, Claude's aliases and ids."""
    if name == "claude":
        return [Model("claude", slug, label, CLAUDE_EFFORTS, None) for slug, label in CLAUDE_MODELS]
    try:
        data = json.loads((USER_CODEX_HOME / "models_cache.json").read_text())
        listed = data.get("models", data) if isinstance(data, dict) else data
        found = [
            Model("codex", m["slug"], m.get("display_name") or m["slug"],
                  tuple(level["effort"] for level in m.get("supported_reasoning_levels", []) if level.get("effort"))
                  or EFFORTS[:5], m.get("default_reasoning_level"))
            for m in listed if isinstance(m, dict) and m.get("slug") and m.get("visibility", "list") == "list"
        ]
    except (OSError, ValueError, KeyError, TypeError):
        found = []
    return found or [Model("codex", slug, label, EFFORTS[:5], "medium") for slug, label in CODEX_FALLBACK_MODELS]


def find_model(name: str, prefer: str | None = None) -> Model:
    """A model by its id, its label, or a short name ("sol", "6-astra", "opus"); the preferred engine's first.

    Short names match the end of an id first ("sol" is gpt-6.1-sol, the newest Sol), then any part of it.
    """
    wanted = name.strip().lower()
    order = [prefer] + [e for e in ENGINES if e != prefer] if prefer in ENGINES else list(ENGINES)
    every = [m for engine_name in order for m in models(engine_name)]
    for test in (lambda m: m.slug.lower() == wanted, lambda m: m.label.lower() == wanted,
                 lambda m: m.slug.lower().endswith("-" + wanted), lambda m: wanted in m.slug.lower()):
        for model in every:
            if test(model):
                return model
    raise ValueError(f"no model called {name!r}; try one of: " + ", ".join(m.slug for m in every))


def model_info(name: str, slug: str | None) -> Model | None:
    return next((m for m in models(name) if m.slug == slug), None) if slug else None


# --------------------------------------------------------------------------- the choice


def split_scope(words: list[str]) -> tuple[str, list[str]]:
    """A leading scope word ("reviews") picks that setting; without one, the words are for every plugin's."""
    if words and str(words[0]).lower() in SCOPE_WORDS:
        return SCOPE_WORDS[str(words[0]).lower()], list(words[1:])
    return "all", list(words)


def scope_file(scope: str = "all") -> Path:
    if scope not in SCOPES:
        raise ValueError(f"unknown setting {scope!r}; pick one of {', '.join(SCOPES)}")
    return CHOICE_FILE if scope == "all" else REVIEW_CHOICE_FILE


def current(path: Path | None = None, scope: str = "all") -> dict[str, Any]:
    """The engine choice, with defaults filled in. An unreadable or unknown choice reads as the default."""
    path = path or scope_file(scope)
    default = SCOPE_DEFAULTS[scope]
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        saved = {}
    choice = json.loads(json.dumps(default))
    if saved.get("engine") in ENGINES:
        choice["engine"] = saved["engine"]
    for name in ENGINES:
        if isinstance(saved.get(name), dict):
            choice[name].update({k: v for k, v in saved[name].items() if k in choice[name]})
    if choice["codex"]["effort"] not in EFFORTS:
        choice["codex"]["effort"] = default["codex"]["effort"]
    if choice["claude"]["effort"] not in (None, *CLAUDE_EFFORTS):
        choice["claude"]["effort"] = None
    return choice


def engine(path: Path | None = None, scope: str = "all") -> str:
    return current(path, scope)["engine"]


def _save(choice: dict[str, Any], path: Path | None = None, scope: str = "all") -> dict[str, Any]:
    path = path or scope_file(scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(choice, indent=1) + "\n")
    tmp.replace(path)
    return choice


def _apply_effort(choice: dict[str, Any], name: str, level: str | None) -> None:
    """Set ``name``'s effort, checked against what its current model accepts; "default" or None clears it."""
    if level in (None, "", "default"):
        info = model_info(name, choice[name]["model"])
        choice[name]["effort"] = (info.default_effort if info and info.default_effort else DEFAULT["codex"]["effort"]) \
            if name == "codex" else None
        return
    info = model_info(name, choice[name]["model"])
    allowed = info.efforts if info else (CLAUDE_EFFORTS if name == "claude" else EFFORTS)
    if level not in allowed:
        model = choice[name]["model"] or "the default model"
        raise ValueError(f"{model} takes effort {', '.join(allowed)}; not {level!r}")
    choice[name]["effort"] = level


def choose(name: str, model: str | None = None, effort: str | None = None, path: Path | None = None,
           scope: str = "all") -> dict[str, Any]:
    """Switch the plugins (or one scope's setting) to engine ``name``; a model or effort given is kept for later."""
    if name not in ENGINES:
        raise ValueError(f"unknown engine {name!r}; pick one of {', '.join(ENGINES)}")
    choice = current(path, scope)
    choice["engine"] = name
    if model:
        picked = find_model(model, prefer=name)
        if picked.engine != name:
            raise ValueError(f"{picked.slug} is a {picked.engine} model, not a {name} one")
        _set_model(choice, picked)
    if effort:
        _apply_effort(choice, name, effort)
    return _save(choice, path, scope)


def _set_model(choice: dict[str, Any], picked: Model) -> None:
    choice["engine"] = picked.engine
    choice[picked.engine]["model"] = picked.slug
    if choice[picked.engine]["effort"] not in (None, *picked.efforts):
        # The old effort doesn't exist for this model (ultra on Luna): fall back to the model's own default.
        choice[picked.engine]["effort"] = picked.default_effort if picked.engine == "codex" else None


def set_model(name: str, effort: str | None = None, path: Path | None = None, scope: str = "all") -> dict[str, Any]:
    """Pick a model by name; picking another engine's model ("opus" while on Codex) switches the engine too."""
    choice = current(path, scope)
    picked = find_model(name, prefer=choice["engine"])
    _set_model(choice, picked)
    if effort:
        _apply_effort(choice, picked.engine, effort)
    return _save(choice, path, scope)


def set_effort(level: str, path: Path | None = None, scope: str = "all") -> dict[str, Any]:
    """The current engine's effort ("default" goes back to the model's own)."""
    choice = current(path, scope)
    _apply_effort(choice, choice["engine"], level)
    return _save(choice, path, scope)


def runs_on(scope: str = "all", choice: dict[str, Any] | None = None, *, now: bool = False) -> str:
    """"agents run on codex (...)" / "PR reviews now run on ...", for replies."""
    return f"{SCOPE_LABELS[scope]} {'now ' if now else ''}run on {describe(choice or current(scope=scope))}"


def describe(choice: dict[str, Any] | None = None) -> str:
    choice = choice or current()
    name = choice["engine"]
    model = choice[name].get("model") or "its default model"
    effort = choice[name].get("effort")
    return f"{name} ({model}, {effort + ' effort' if effort else 'default effort'})"


def options() -> dict[str, Any]:
    """Every engine's models and efforts, for the dashboard's pickers."""
    return {name: [m.to_dict() for m in models(name)] for name in ENGINES}


def claude_model_args(choice: dict[str, Any] | None = None) -> list[str]:
    """``--model`` and ``--effort`` for a claude run, each only when one was chosen."""
    picked = (choice or current())["claude"]
    args = ["--model", picked["model"]] if picked.get("model") else []
    return args + (["--effort", picked["effort"]] if picked.get("effort") else [])


def listing(choice: dict[str, Any] | None = None, scope: str = "all") -> str:
    """`agents model` with no name: the current pick, then every model of both engines."""
    choice = choice or current(scope=scope)
    lines = [f"now: {runs_on(scope, choice)}"]
    if scope == "all":
        lines.append(f"      {runs_on('reviews')} (`model reviews <name>`)")
    lines.append("")
    for name in ENGINES:
        lines.append(f"{name}:")
        for m in models(name):
            mark = "*" if choice["engine"] == name and choice[name]["model"] == m.slug else " "
            default = f", default {m.default_effort}" if m.default_effort else ""
            lines.append(f" {mark} {m.slug:<20} {m.label:<16} effort {'/'.join(m.efforts)}{default}")
    lines.append("")
    prefix = "" if scope == "all" else f"{scope} "
    lines.append(f"pick one: `model {prefix}<name>` (a short name works: sol, astra, opus); effort: `effort {prefix}<level>`")
    return "\n".join(lines)


# --------------------------------------------------------------------------- the Codex home


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {_toml_value(v)}" for k, v in value.items()) + " }"
    raise TypeError(f"cannot write {type(value).__name__} to TOML")


def _table(name: str, values: dict[str, Any]) -> str:
    lines = [f"[{name}]"] + [f"{json.dumps(k)} = {_toml_value(v)}" for k, v in values.items()]
    return "\n".join(lines) + "\n"


def mcp_servers(names: list[str], user_config: Path | None = None, *, act: bool = False) -> dict[str, dict[str, Any]]:
    """The named MCP servers from the interactive Codex config: read-only, or with Linear's writes for an approved run."""
    path = user_config or USER_CODEX_HOME / "config.toml"
    try:
        found = tomllib.loads(path.read_text()).get("mcp_servers", {})
    except (OSError, tomllib.TOMLDecodeError):
        found = {}
    servers: dict[str, dict[str, Any]] = {}
    for name in names:
        server = found.get(name)
        if not isinstance(server, dict):
            continue
        # Per-tool approvals (Linear's save_issue is approved interactively) never carry over.
        server = {k: v for k, v in server.items() if k != "tools"}
        if name == "linear":
            server["enabled_tools"] = LINEAR_READ_TOOLS + (LINEAR_WRITE_TOOLS if act else [])
        if name in APPROVED_MCP_TOOLS:
            approved = APPROVED_MCP_TOOLS[name] + (LINEAR_WRITE_TOOLS if act and name == "linear" else [])
            server["tools"] = {tool: {"approval_mode": "approve"} for tool in approved}
        if name in READ_ONLY_MCP_SERVERS:
            server["default_tools_approval_mode"] = "approve"
        servers[name] = server
    return servers


def codex_config(choice: dict[str, Any], servers: dict[str, dict[str, Any]],
                 write_dirs: list[Path] | None = None) -> str:
    """config.toml for an unattended Codex home: read-only, or (``write_dirs`` given) writable there only."""
    top = {
        "model": choice["codex"]["model"],
        "model_reasoning_effort": choice["codex"]["effort"],
        # Nobody is there to approve anything; whatever would need approval is refused.
        "approval_policy": "never",
        "default_permissions": "background",
        "project_doc_max_bytes": 131072,
        "project_doc_fallback_filenames": ["CLAUDE.md"],
    }
    parts = [
        "# Written by ~/.agents/engine/engine.py before every unattended run. Edits here are lost.\n",
        "\n".join(f"{k} = {_toml_value(v)}" for k, v in top.items()) + "\n",
        # The runners hand some runs keys (on-call's Datadog keys); keep them in the commands' environment.
        _table("shell_environment_policy", {"inherit": "all", "ignore_default_excludes": True}),
        _table("permissions.background.filesystem",
               {":root": "read", **{str(p): "write" for p in write_dirs}} if write_dirs is not None
               else {":root": "read", **{str(p): "none" for p in HIDDEN_PATHS}}),
        _table("permissions.background.network", {"enabled": True}),
    ]
    for name, server in servers.items():
        nested = {k: v for k, v in server.items() if isinstance(v, dict)}
        flat = {k: v for k, v in server.items() if not isinstance(v, dict)}
        parts.append(_table(f"mcp_servers.{json.dumps(name)}", flat))
        for key, value in nested.items():
            if key == "tools":
                for tool, settings in value.items():
                    parts.append(_table(f"mcp_servers.{json.dumps(name)}.tools.{json.dumps(tool)}", settings))
            else:
                parts.append(_table(f"mcp_servers.{json.dumps(name)}.{key}", value))
    return "\n".join(parts)


def _link(target: Path, link: Path) -> None:
    if link.is_symlink() and Path(os.readlink(link)) == target:
        return
    if link.is_symlink() or link.is_file():
        link.unlink()
    elif link.is_dir():
        shutil.rmtree(link)
    link.symlink_to(target)


def default_write_dirs(repos: list[str] | None = None) -> list[Path]:
    """Where an approved run may write: the skills' worktrees, each repo's git data (worktrees and commits
    live there), the temp folder and the hub's caches. Never a main checkout's files."""
    dirs = [Path.home() / "dev" / ".claude" / "worktrees", Path(os.environ.get("TMPDIR", "/tmp")).resolve(),
            Path("/private/tmp"),
            # Tools' caches: commit hooks (pre-commit, ruff), npm and pip/poetry write there.
            Path.home() / ".cache", Path.home() / ".npm", Path.home() / "Library" / "Caches"]
    for repo in repos or []:
        git_dir = Path(repo).expanduser() / ".git"
        if git_dir.is_dir():
            dirs.append(git_dir)
    for directory in dirs:
        if not directory.exists() and str(directory).startswith(str(Path.home())):
            directory.mkdir(parents=True, exist_ok=True)
    return dirs


def act_hooks(settings: Path | None = None) -> dict[str, Any]:
    """hooks.json for an approved Codex run: the guards an approved Claude run loads, each listed once.

    Nobody can answer a schema or prompt question in these runs, so the guards (~/.agents/hooks) are what
    stops a commit that adds a table or changes a prompt he has not approved. Claude's matchers name
    Claude's tools, so they are dropped: each guard reads the command or patch it is handed and lets
    everything else through.
    """
    try:
        groups = json.loads((settings or ACT_CLAUDE_SETTINGS).read_text()).get("hooks") or {}
    except (OSError, ValueError):
        groups = {}
    out: dict[str, list[dict[str, Any]]] = {}
    for event, entries in groups.items():
        seen: list[dict[str, Any]] = []
        for entry in entries:
            seen += [hook for hook in entry.get("hooks") or [] if hook not in seen]
        out[event] = [{"hooks": [hook]} for hook in seen]
    return {"description": "Written by ~/.agents/hub/core/engine.py from act-claude-settings.json. Edits here are lost.",
            "hooks": out}


def prepare_codex_home(mcp_names: list[str] | None = None, home: Path | None = None,
                       choice: dict[str, Any] | None = None, *, act: bool = False,
                       write_dirs: list[Path] | None = None) -> Path:
    """Build (or refresh) an unattended Codex home and return it, for CODEX_HOME.

    The read-only home is for every ordinary run. ``act=True`` builds the home
    for a run Aakif approved with a button: it may write in ``write_dirs``,
    push, open PRs and write Linear tickets, reads his AGENTS.md, and its own
    rules (act.rules) still refuse merging, approving, force-pushing and az.
    """
    choice = choice or current()
    home = home or (ACT_CODEX_HOME if act else CODEX_HOME)
    rules = ACT_RULES_FILE if act else RULES_FILE
    home.mkdir(parents=True, exist_ok=True)
    (home / "rules").mkdir(exist_ok=True)
    (USER_CODEX_HOME / "sessions").mkdir(parents=True, exist_ok=True)
    _link(USER_CODEX_HOME / "auth.json", home / "auth.json")
    # One session store, so `codex resume <id>` on the laptop finds these runs (and an approved run can
    # pick up the read-only session that proposed it).
    _link(USER_CODEX_HOME / "sessions", home / "sessions")
    if act and AGENTS_MD.exists():
        _link(AGENTS_MD, home / "AGENTS.md")  # his rules for tickets, migrations, PRs
    hooks = home / "hooks.json"
    if act:
        # Run with codex_command(run_hooks=True): Codex skips a hook nobody has trusted in this home.
        hooks.write_text(json.dumps(act_hooks(), indent=2) + "\n")
    else:
        hooks.unlink(missing_ok=True)  # a read-only run cannot commit, so it loads none
    for stale in (home / "rules").glob("*.rules"):
        if stale.name != rules.name:
            stale.unlink()
    shutil.copyfile(rules, home / "rules" / rules.name)
    config = home / "config.toml"
    # Two runs can prepare the home at once; each writes its own temporary file.
    tmp = config.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(codex_config(choice, mcp_servers(mcp_names or [], act=act),
                                (write_dirs or default_write_dirs()) if act else None))
    tmp.chmod(0o600)  # it carries MCP keys copied from the interactive config
    tmp.replace(config)
    return home


GIT_HOOKS = HERE / "git-hooks"


def act_git_env() -> dict[str, str]:
    """Git settings for an approved action's commands: its hooks go through git-hooks/, whose pre-push
    refuses a force-push or a branch delete however the push is typed, then runs the repo's own hooks.
    (A push with --no-verify skips every hook; act.rules and the instructions are what stop that.)"""
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(GIT_HOOKS)}


def codex_env(home: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {**os.environ, **(extra or {}), "CODEX_HOME": str(home)}
    return env


def codex_command(cwd: Path, output: Path, *, session: str | None = None,
                  schema: Path | None = None, images: list[str] | None = None,
                  run_hooks: bool = False) -> list[str]:
    """One unattended ``codex exec`` turn (a new session, or ``session`` resumed); the prompt goes on stdin.

    Model, effort, sandbox and approvals come from the home's config.toml, so a
    resumed turn gets the same limits as the first. ``run_hooks`` is for a home whose hooks.json the hub
    wrote itself (an approved run's guards): Codex runs only hooks someone trusted by hand, and nobody
    opens these homes to do that.
    """
    cmd = [CODEX, "exec"]
    if session:
        cmd += ["resume"]
    if run_hooks:
        cmd += ["--dangerously-bypass-hook-trust"]
    for image in images or []:
        # Before the other flags: `-i` takes several values and would swallow a positional after it.
        cmd += ["-i", image]
    cmd += ["--json", "--skip-git-repo-check", "-o", str(output)]
    if not session:
        # `exec resume` takes neither: a resumed session keeps its first turn's folder.
        cmd += ["--color", "never", "-C", str(cwd)]
    if schema is not None:
        cmd += ["--output-schema", str(schema)]
    if session:
        cmd += [session]
    return cmd + ["-"]


class CodexEvents:
    """Collects what a ``codex exec --json`` run reports: its session, its last message, token use, errors."""

    def __init__(self) -> None:
        self.session: str | None = None
        self.last_message = ""
        self.usage: dict[str, Any] = {}
        self.error: str | None = None
        self.refused = 0

    def feed(self, line: str) -> dict[str, Any] | None:
        try:
            event = json.loads(line)
        except ValueError:
            return None
        if not isinstance(event, dict):
            return None
        kind = event.get("type")
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        if kind == "thread.started":
            self.session = event.get("thread_id") or self.session
        elif kind == "item.completed" and item.get("type") == "agent_message":
            self.last_message = str(item.get("text") or "")
        elif kind == "item.completed" and item.get("type") == "command_execution":
            if "rejected" in str(item.get("aggregated_output") or "").lower() and item.get("exit_code") is None:
                self.refused += 1
        elif kind == "turn.completed":
            self.usage = event.get("usage") or {}
        elif kind in ("turn.failed", "error"):
            detail = event.get("error") if isinstance(event.get("error"), dict) else event
            self.error = str(detail.get("message") or detail)[:500]
        return event

    def tokens(self) -> int | None:
        if not self.usage:
            return None
        return int(self.usage.get("input_tokens") or 0) + int(self.usage.get("output_tokens") or 0)


def final_text(output: Path, events: CodexEvents) -> str:
    try:
        text = output.read_text().strip()
    except OSError:
        text = ""
    return text or events.last_message.strip()


# --------------------------------------------------------------------------- the command


def main(argv: list[str] | None = None) -> int:
    """`agents engine [reviews] [codex|claude] [--model M] [--effort E]`."""
    scope, argv = split_scope(list(sys.argv[1:] if argv is None else argv))
    parser = argparse.ArgumentParser(prog="agents engine", description="Pick Codex or Claude for every plugin "
                                     "(or, with `reviews` first, for PR reviews only).")
    parser.add_argument("engine", nargs="?", choices=ENGINES, help="switch to this engine; omit to print the choice")
    parser.add_argument("--model", help="model for that engine (kept for later switches)")
    parser.add_argument("--effort", choices=EFFORTS, help="effort for that engine (kept for later switches)")
    args = parser.parse_args(argv)
    if args.engine is None:
        if args.model or args.effort:
            parser.error("name the engine the model or effort is for")
        print(runs_on(scope))
        return 0
    try:
        choice = choose(args.engine, args.model, args.effort, scope=scope)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"{runs_on(scope, choice, now=True)}; the next job uses it, no restart needed")
    return 0


def model_main(argv: list[str]) -> int:
    """`agents model [reviews] [name] [--effort E]`."""
    scope, argv = split_scope(argv)
    parser = argparse.ArgumentParser(prog="agents model", description="Pick the model (and its engine).")
    parser.add_argument("name", nargs="?", help="model id or short name (sol, astra, opus...); omit to list them")
    parser.add_argument("--effort", choices=EFFORTS)
    args = parser.parse_args(argv)
    if not args.name:
        print(listing(scope=scope))
        return 0
    try:
        choice = set_model(args.name, args.effort, scope=scope)
    except ValueError as exc:
        print(exc)
        return 2
    print(f"{runs_on(scope, choice, now=True)}; the next job uses it")
    return 0


def effort_main(argv: list[str]) -> int:
    """`agents effort [reviews] [level|default]`."""
    scope, argv = split_scope(argv)
    if not argv:
        print(runs_on(scope))
        return 0
    try:
        choice = set_effort(argv[0], scope=scope)
    except ValueError as exc:
        print(exc)
        return 2
    print(f"{runs_on(scope, choice, now=True)}; the next job uses it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
