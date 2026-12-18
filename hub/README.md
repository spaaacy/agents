# Agents hub

One background process on this Mac runs every unattended agent: it answers Aakif, and the teammates who tag it, in Slack (`slack_ask`; once it answers in a thread with other people it keeps answering their replies there until he writes in it himself), investigates Datadog pages while he is on call (`on_call`), and reviews the PRs he is tagged on in #devs (`pr_review`). It has one job queue, one Slack connection, one switch between Codex and Claude, a local dashboard, and control commands in Slack. It replaces the three separate services (slack-claude, on-call-runner, slack-pr-review) that were built one at a time.

## How it fits together

- Plugins notice work and do it. Each one is a module under `plugins/` with a `Plugin` subclass. Its sources (a Slack event, a poll of Datadog, a search of #devs) run on their own threads and only add jobs to the queue. Its `handle(job, ctx)` does one job, normally one agent turn through `ctx.run_agent(...)`, and returns a `JobResult`.
- The scheduler (`core/scheduler.py`) runs queued jobs on a few worker threads (`scheduler.slots` in `config.json`, 2 by default), highest priority first, each plugin under its own limit (`max_concurrent`). An on-call page goes ahead of a PR review.
- When a job starts, Dot DMs Aakif one short line (`Scheduler._tell_started`, the words from each plugin's `started_line(job)`): "reviewing envoyai-web#1022". Jobs he asked for himself (a Slack question, `!review`, `!bg`, `!linear_sweep run`, a tapped button, a retry) get none, since each was answered on the spot; nor does a Linear sweep (it DMs what moved), or a page investigation or a background task that may change things, which open with a message of their own. A failed DM never stops the job.
- The job store (`core/store.py`) is one SQLite file. Every job keeps its state (queued, running, done, failed, cancelled), the engine and session that ran it, the link to what it produced, its token count or cost, and its error. A job left running when the hub stopped is marked failed, never counted as done; retry it.
- The agent runner (`core/agent.py`) runs one turn on Codex or Claude, whichever the switch names, with the same limits for every plugin. Sessions are stored with their engine, so a thread one agent started is never handed to the other.
- Slack (`core/slack.py`) is one Socket Mode connection shared by all plugins. The bot's name is read from Slack at start, so renaming the app needs no code change. Tokens stay in the Keychain under the names in `config.json` (`slack.keychain`).

## Adding an agent

1. Create `plugins/<name>/plugin.py` with a subclass of `hub.core.plugin.Plugin`. Set `name` (must match the config key), `title`, `priority` (higher runs first) and `max_concurrent`.
2. Implement `start()` to launch its sources (use `self.spawn(loop, "name")` for a thread, or `self.hub.slack.subscribe(handler)` for Slack events) and `handle(job, ctx)` to do one job. Enqueue with `self.enqueue(title, payload, dedupe=...)`; the dedupe key keeps a redelivered event from becoming a second job.
3. Optional: `started_line(job)` (the DM line as a job starts, None for no DM), `status()` (facts for the dashboard), `checks()` (lines for `agents check`), `commands()` (control commands, `!<name> <cmd>`), `cli()` (one-shot terminal commands, `agents <name> <cmd>`).
4. Put its settings in `plugins/<name>/config.json` (allow lists, timeouts, its own options). Keys under the plugin's entry in the hub's `config.json` override single values.
5. Add one line to `config.json`'s `plugins`: `"<name>": {"class": "hub.plugins.<name>.plugin:<Class>"}`. `"enabled": false` turns a plugin off without removing it.
6. Restart the hub. Each plugin gets its own key-value scope (`self.get`/`self.put`), its own folder under `~/.agents/state/hub/plugins/<name>/`, and a run folder per job.

## Codex or Claude

```sh
agents engine                                            # what agents run on now
agents engine codex                                      # Codex (gpt-6.1-sol, medium effort by default)
agents engine codex --model gpt-6.1-sol --effort medium  # change the Codex model or effort; kept for later switches
agents engine claude                                     # Claude
agents model                                             # every model of both engines with its effort levels
agents model opus                                        # pick a model by id or short name (sol, astra, opus...); switches the engine to match
agents effort xhigh                                      # the current model's effort; `default` goes back to the model's own
agents model reviews astra --effort xhigh                # PR reviews only: `reviews` first works with engine, model and effort
```

The choice is read before every job, so it applies to the next one with no restart; a job already running finishes on its engine. It is stored in `~/.agents/state/engine.json`. PR reviews have a setting of their own (`~/.agents/state/engine-reviews.json`, Codex on gpt-6-astra at xhigh effort by default), changed the same way with `reviews` as the first word; the other plugins never read it. The dashboard's Codex/Claude toggle with its model and effort pickers, and Slack's `!engine`, `!model` and `!effort`, do the same. Codex's model list is the one its CLI caches (`~/.codex/models_cache.json`); Claude's is its aliases (fable, opus, sonnet, haiku) and full ids. How each engine is locked down for unattended runs is described in `~/.agents/README.md` ("Background agents: the hub") and `core/engine.py`.

## Dashboard

`agents open`, or http://127.0.0.1:8765 while the hub runs. Its `/open/<session>` address sends the browser to the VS Code extension's `vscode://anthropic.claude-code/open?session=<id>` link, which opens that Claude session in a Claude tab: Slack does not make a `vscode://` link clickable, so every hub post that offers a Claude session back (on-call reports, follow-ups, background jobs, a `slack_ask` answer in a session's thread) carries an "open in VS Code" link to it beside the resume command (`agent.pickup`). The VS Code window that catches the link has to be on the folder the session ran in. The extension leaves sessions started with `claude -p` out of its list (Claude marks them `sdk-cli`), so the runs a post hands back (on-call reports, follow-ups, background jobs; `AgentTask.show_in_editor`) are labelled `agents-hub` instead; the rest stay out of the list, which is why the Linear sweep's post keeps the command alone. One page, refreshed every few seconds:

- Header: which agent runs (with the Codex/Claude toggle), the Slack connection and the bot's current name, how many jobs are running out of the slots, how long the hub has been up, and a box for any control command.
- One card per plugin: on or paused (click to change), its live facts (last poll, errors, whether it is on call, and so on), and this week's counts.
- The job feed, newest first, filterable by plugin and state: what each job is, how long it took, the engine, tokens or cost, and a link to what it produced (the Slack answer, the posted review, the on-call report).
- A job's detail: summary, error, link, the command to resume its session on the laptop (with a copy button), retry or cancel, and the agent's work as it streams (commands run, tools called, refusals, its messages; thinking and raw tool output stay in the run folder).

It listens on 127.0.0.1 only. Every request must name the dashboard in its Host header, and every change (POST) needs the token from `/api/token` in an `X-Hub-Token` header plus no Origin or the dashboard's own. Another website open in the browser can send a request but cannot read the token, so it cannot change anything. The token is new at each start and kept in `~/.agents/state/hub/dashboard.token` (readable only by this user), where the `agents` command finds it.

## Control commands in Slack

In the bot's DM, a message from Aakif that starts with `!` is a command, never a question for an agent; the answer comes back in the thread.

```
!status                 what is running, queued and failed, per plugin
!jobs [plugin]          the last jobs
!job <id>               one job: state, link, error, resume command
!engine [codex|claude] [--effort E] [--model M]
!engine reviews ... / !model reviews ... / !effort reviews ...   the same, for PR reviews only
!retry <id>             run a finished job again
!cancel <id>            stop a running or queued job
!pause <plugin>         stop starting new jobs for it (its sources keep queueing)
!resume <plugin>
!<plugin> <command> ... a plugin's own command
!help
```

A job id can be shortened to any unique prefix. The prefix is `slack.control_prefix` in `config.json`.

## The `agents` command

```sh
agents status                 engine, plugins, Slack, running and queued jobs
agents check                  tokens, sign-ins, CLIs, per plugin; posts nothing
agents engine [codex|claude] [--model M] [--effort E]
agents jobs [plugin]          the last jobs; also: job <id>, retry <id>, cancel <id>, pause <plugin>, resume <plugin>
agents open                   the dashboard in the browser
agents watch [--plugin NAME]  live view in this terminal; --once prints the status and the last 15 jobs
agents <plugin> <cmd> ...     a plugin's one-shot command, run in this terminal (agents <plugin> lists them)
```

Commands that change the running hub go to it through the dashboard's local API. With the hub stopped, `status` and `jobs` read the job store directly. `agents watch` reads the store and the run folders directly, so it works either way and never changes anything.

## Setup

Done once. `bin/agents` is linked into `~/.local/bin` by `install.sh`.

```sh
# The Python environment (Python 3.12, slack_sdk only)
/Users/aakifmohamed/.pyenv/versions/3.12.8/bin/python3 -m venv ~/.agents/hub/.venv
~/.agents/hub/.venv/bin/pip install slack_sdk

agents check                                                       # tokens, Slack, CLIs, each plugin; posts nothing
cp ~/.agents/hub/ai.envoy.agents-hub.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ai.envoy.agents-hub.plist   # start now and at every login
```

```sh
launchctl kickstart -k gui/$(id -u)/ai.envoy.agents-hub                              # restart, e.g. after a code change
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/ai.envoy.agents-hub.plist     # stop
tail -f ~/.agents/state/hub/hub.log                                                  # the hub's log
```

The LaunchAgent restarts the hub after a crash, not after a clean exit. Its own output goes to `~/.agents/state/hub/launchd.log`.

## Where state lives

Everything is under `~/.agents/state/hub/` (not in git):

- `hub.sqlite3`: the job queue and history, and each plugin's key-value scope (`kv` table, scope = plugin name; pauses live under scope `hub`).
- `runs/<job id>/`: one folder per job, with the agent's `events.jsonl` and any scratch files the plugin keeps.
- `plugins/<name>/`: a plugin's own files.
- `status.json`: the hub's heartbeat, written every 10 seconds; `agents status` and `agents watch` read it to tell whether the hub runs.
- `hub.log`, `launchd.log`, `dashboard.token`.

Nothing is deleted automatically.

The on-call notebook lives beside it, in `~/.agents/state/on-call/`: `notes.jsonl` (append-only, kept forever) and `notebook.md` (the same, rendered: this shift first). See "The on-call notebook" below.

## The on-call notebook

One record of what each Datadog page turned out to be, shared by the hub and every Claude or Codex session on this Mac (`hub/core/oncall_notes.py`, stdlib only). Entries are shift marks, investigations and notes. The `on_call` watcher marks each shift with its real start from Datadog's on-call schedule; every page investigation reads the notebook first (this shift's entries about the paging monitors in full, then the rest of the shift, then earlier shifts' entries about the same monitors) and saves its report after. A local `/on-call` run does the same through the agents-hub tools `oncall_notes` and `oncall_note`; Slack answers read it with `python3 ~/.agents/hub/core/oncall_notes.py show`. By hand: `agents oncall`, `agents oncall search <words>`, `agents oncall note <text> [--monitor "ID name"]`, and the same as `!oncall ...` in Slack. Counts and ids only, never customer message text.

## Tests

```sh
cd ~/.agents && PYTHONPATH=. hub/.venv/bin/python -m unittest discover -s hub/tests -t .
```

## Known limits

- The Mac must be awake and online. Slack retries a missed event a few times, then drops it; the on-call and PR-review sources catch up from their checkpoints after a sleep.
- Jobs run on threads in one process: a hub restart stops every running job (they are marked failed, to retry), and a plugin bug that crashes the process stops them all until launchd restarts it.
- The dashboard has no login of its own: anyone who can run programs as this user on this Mac can use it, the same as they could run the agents directly.
- `agents watch` and the dashboard show the agent's work as the engine reports it; a step the engine does not report is not shown.

## Buttons, approved actions, the sweep, and staying awake

- `pr_review` puts a check mark on a #devs message, as Aakif (the user token), once he has approved on GitHub every PR the message asked him for, which is how everyone in #devs uses it (his call, 2026-12-01: never on Dot's own review, which only comments). It looks every 3 minutes, for 14 days after the message. A PR closed without his approval is not waited for, and an approval from before the message does not count.
- `pr_review` reviews in a checkout that can run the touched tests. Frontends get a copy of the main checkout's `node_modules`. A backend checkout gets the main checkout's poetry environment linked as `.venv` (poetry keys an environment by folder, so `poetry run` there used to make an empty one and no backend review ran a test), `ENVIRONMENT=test`, a `PYTHONPATH` that puts the review checkout's own `envoy`, `tms-ingestion` and `evalkit` ahead of the main checkout's (the shared environment's `.pth` files name the main checkout), and the one key that decrypts `secrets/test.ejson`: the key the main checkout's file names, linked alone, never the `ejson-keys` folder, which also holds the deployed environments' keys (`domain.reuse_dependencies`, `domain.test_env`).
- `pr_review` takes a second look on its own. Every 10 minutes it checks the reviews it posted in the last 14 days (never one posted before this was first switched on: it does not reach back to old rounds by itself); when the PR has moved past the reviewed commit, the author has answered (a reply under one of the review's comments, a PR comment that links the review, or the review asked for again) and both have been still for 15 minutes, it queues one more review of the PR (`queue_second_looks`, `domain.follow_up_due`). That run is handed the earlier review with its replies, settles every finding of it (the review skill's Second look rule) and posts under the same guards as any review. One per PR; a further look is a #devs tag or `!review`. `"second_look": false` in the plugin's `config.json` turns it off. Any re-review of a PR the bot already posted on is handed that earlier review the same way, since the reviewer cannot read inline comments itself, and runs as a second look whenever the author has replied under it, so a `!review` or a new #devs tag after the fixes gets the same treatment.
- `slack_ask` answers teammates who tag the bot, not only Aakif (2026-12-16; `"teammates"` in its `config.json`: `true` for every full member of his Slack workspace, a list of Slack user ids for only those people, `false` for him alone). A tag in a channel or thread the bot is in is answered as the bot. In a DM or group DM with him, a message that tags the bot anywhere, or starts with a trigger word, is answered under his name, as when he tags it himself (a group DM the bot is not in needs the trigger word: Slack sends no mention event there). Never let in, whatever the setting says: a bot, a guest, a deactivated account, someone from another company in a shared channel, and anyone Slack could not be asked about (`Teammates`, asked once an hour per person). Still his alone: the bot's own DM (a teammate's DM with the bot is not answered: only his sign-in being able to read a DM tells it from his, `owners_dm`), the `!` commands, the stop button and every approve-to-act button. He gets one DM line when a teammate's request starts ("sam tagged me here: ..."). The agent is told who asked, never reads his own Claude or Codex sessions for anyone else, and shows nobody a secret; under Codex those two are instructions, not a wall, since a read-only run can read any file on this Mac.
- Read-only GitHub API calls go through `core/gh_get.py` (`python3 ~/.agents/hub/core/gh_get.py <api path> [--paginate] [--jq <expression>] [--accept <media type>]`): `gh api` with the method fixed to GET, a REST path on github.com only, never GraphQL, another host or a request body. `gh api` itself stays refused in every read-only run (`background.rules`, the Claude deny lists), because one `-f` field turns a call into a write; its refusal message names the script. `slack_ask` is told about it and allowed to run it.
- `pr_review` reviews a PR again when it moved during the review. The publisher never posts a review of a commit the PR has left, so a push, or a merge of the base, a few minutes into a run used to end with nothing posted, nothing queued and, for a #devs tag, nothing said (3 of 73 requests to 2026-12-15, two of them in two days). Now the same request goes back in the queue once, under a job marked `rerun` (`review_again`), and that run reviews the new commit and posts as usual. A PR that moves again during the rerun is not chased: the owner gets one DM saying nothing was posted, and `!review` it when it settles. A PR that merged or closed during the review is left alone. A draft he taps Post on after the PR moved is still only refused, as before.
- Approve-to-act buttons (`core/actions.py`): the on-call report's follow-ups ("Do 1", "Do 2"...), actions the Slack bot proposes (`PROPOSED:` lines in its answer) and drafted PR reviews ("Post this review", "Skip") come with buttons. A tap by Aakif, once, within a week, queues a job; the button is replaced by a "started" note.
- Approved actions run in act mode (`core/agent.py`): Codex from its own home (`~/.agents/state/codex-home-act`) that may write only in worktrees under `~/dev/.claude/worktrees`, the repos' git data, the temp folder and tools' caches, reads AGENTS.md, and may push a branch, open a draft PR and write Linear tickets and comments; Claude with `core/act-claude-settings.json` and `ACT_CLAUDE_TOOLS`. `core/act.rules` refuses merging, approving, closing, `gh api`, force-pushing, deleting branches, `git stash`/`reset`/`clean`, skipping hooks and `az`. Git's hooks go through `core/git-hooks/`, whose pre-push refuses any push that would rewrite or delete a remote branch however it is typed, then runs the repo's own hooks. A push with `--no-verify` skips hooks; the rules and the instructions are what stop that. Both engines also load the three guards from `~/.agents/hooks` (docker, schema, prompt), so a commit or push that adds a table or column, or changes a prompt, that he has not approved for that branch is refused and the run reports what it would have changed: nobody can answer a question in these runs. The list lives once, in the hooks of `core/act-claude-settings.json`; `engine.act_hooks()` writes Codex's `hooks.json` from it into the act home, and the run passes `--dangerously-bypass-hook-trust` because Codex skips any hook nobody trusted by hand. Read-only runs load none (they cannot commit).
- `linear_sweep` moves Aakif's tickets to the state their code reached, on its own (his call, 2026-11-12), after every staging or production promotion in backend, web and the extension (checked every 10 minutes) and daily at 09:30, then DMs what moved; a run that moved nothing sends no report. `!linear_sweep run` runs one now.
- Slack's agent view (`features.agent_view` in the manifest): the bot shows as an agent in Slack's Messages tab with suggested prompts, each request shows Slack's working state, and its stop button cancels the running job. Slack shows no custom status text there.
- The hub keeps the Mac awake while it is on the charger (`caffeinate -s` for as long as the hub runs; `power.stay_awake_on_charger` in config.json). Closing the lid still sleeps it unless an external display keeps it open.

## From your own Claude and Codex sessions: the agents-hub MCP server

`hub/mcp_server.py` is an MCP server (stdio) registered for both CLIs from `mcp/servers.json` ("agents-hub"; `python3 mcp/render.py claude --apply` and `codex --apply`). It gives a session seven tools, each a call to the running hub's local API except the notebook's two, which read and write the file directly (so they work with the hub stopped):

- `slack_me`: DM Aakif now from the bot. From a Claude session (Claude Code hands its MCP servers `CLAUDE_CODE_SESSION_ID`) the message starts a thread recorded as that session's (`core/session_threads.py`), with a line under it telling him to reply in the thread, and the tool's answer names the thread. A session that wants his reply runs `agents await-reply <thread>` with Bash in the background: it asks the hub every 5 seconds, which marks the thread as awaited, and ends with what he wrote, which wakes the session (`--after <ts>` for the next one, `--timeout` 3600 s by default, exit 3 when nothing came). While it runs, `slack_ask` leaves his replies in that thread to the session: it holds each one for it and reacts 👀. Once nothing has asked for 90 seconds, `slack_ask` answers there as before, told that a session started the thread and given the command that resumes it.
- `remind_me`: a reminder the `reminders` plugin posts when due (in 2h, at 3pm, tomorrow 9am, fri 10:30, 2026-11-14 09:00), with snooze buttons. Also `!remind`, `!reminders`, `!unremind` in Slack.
- `run_in_background`: a task for the `background` plugin, run read-only in the folder the session is in (when that is a repo or worktree the hub knows), its answer in his DM, with buttons for any changes it proposes. `allow_changes` makes it ask for an OK in Slack first, then run in act mode. Also `!bg [--changes] <task>`.
- `hub_status`, `hub_job`: what the hub is doing, one job's result.
- `oncall_notes`, `oncall_note`: read the on-call notebook (this shift first; `monitors` adds earlier entries about them, `query` searches) and add to it.

The hub's own runs never load it (their Codex homes list their servers, and PR reviews turn it off), so an agent can't queue work for itself.

## Your own sessions

`core/sessions.py` reads Aakif's saved Claude Code and Codex sessions (VS Code, desktop or terminal; Claude's in `~/.claude/projects`, Codex's in `~/.codex/sessions`): `python3 ~/.agents/hub/core/sessions.py list [--hours 72] [--repo NAME]` and `show <id> [--tail 60]`. The hub's own runs (`claude -p`, `codex exec`, Codex's automatic-review helpers) are left out unless `--all`. The Slack bot and background tasks are told about it, so "what's my backend session doing?" in Slack gets an answer from the transcript. Nothing is sent anywhere; it reads files on this Mac. There is no live list: a session shows as recent from when its file last changed.

