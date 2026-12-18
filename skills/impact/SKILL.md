---
name: impact
description: Keep the product-side record of what a pull request (or every open PR for a Linear ticket) delivers, from the day it opens until it merges - what changes for carriers, customers, reps and admins, the defaults and switches, who is left out, what it takes to ship, a flowchart of how the change works, real screenshots of every screen or email it changes (before and after), and a diagram of its new tables and columns - with no code or jargon in the words. Every follow-up change is a new numbered version that says what changed. The record is one page in one fixed layout, exported as a dark PDF that is posted on the ticket and linked from the PR. Runs on its own when /pickup opens a PR and after an /address-review or /fix round that changes what the PR delivers. `text` gives the short chat summary only; `schema` only the database part. Use when the user asks what a PR delivers, for a product summary or TL;DR of a PR, what a change means for users, what it looks like, how it works, or to see a PR's schema or database changes.
---

Target: $ARGUMENTS. A PR number or URL is that PR; a Linear key (`ENG-1234`) or URL means every open PR for that ticket across the repos. A bare number is looked up in the current repo first, then `envoyai-web`, `envoyai-chrome-plugin`, `envoyai-chat-ui` (backend PRs are in the 2000s, the others are lower; never guess across repos, ask if two match). Nothing means the PR or ticket this conversation is about (`Shared skill arguments` in `~/.agents/AGENTS.md`), else the open PR for the current branch; if there is none, ask which PR with the client's structured question tool and stop.

Modes, from a trailing word or the user's ask:
- default: the record (below), plus a short summary in chat.
- `text` (or `brief`, `quick`): the chat summary only. Nothing is written, drawn or posted.
- `schema` (or `db`, `tables`, or asking to see the schema or database changes): the same record, with the chat summary showing only the database part.

Flow: one record per ticket, covering every PR the ticket has (a PR with no ticket gets its own). `/pickup` writes version 1 when it opens the PR; `/address-review` and `/fix` add a version after a round that changes what the PR delivers; run by hand, it brings the record up to date. Read-only on the code. What it writes: the record's folder under `~/.agents/state/impact/`, temporary checkouts for screenshots (removed at the end), a private page for Aakif, and, only for pull requests Aakif opened (`gh pr view --json author` against `gh api user --jq .login`), one comment on the ticket and the `## Impact` section of each PR's body. Someone else's PR gets the record and the PDF locally and nothing posted. Anything posted is plain professional English whatever the chat voice.

## Read

- `gh pr view <pr> -R envoy-ai/<repo> --json number,title,body,state,isDraft,author,baseRefName,headRefName,headRefOid,baseRefOid,mergedAt,url`, plus `gh pr diff <pr>` and the changed file list.
- The ticket(s) the PR names, through the Linear tool when one is available: the ask, and any product decisions in the comments.
- The ticket's other PRs (`gh pr list -R envoy-ai/<repo> --search "<KEY>" --state all` in the web, extension and chat-ui repos, plus any the body names). A web, extension or chat-ui sibling is where most of what a person sees lives, so its screens belong in the record too.
- When the PR folds in other tickets' work, each of those is part of what it delivers.
- The record so far, when there is one: `~/.agents/state/impact/<key>/record.json` (`<key>` is the ticket key, else `<repo>-<number>`). It, not this conversation, is what a later run compares against.

The PR body can be stale after review rounds. Where the body and the code disagree, the code wins; where a behaviour is unclear from both, say so instead of guessing.

## What changes (the words)

Write these first; the record's top section and the chat summary are both made of them.

```
<one sentence: what the PR delivers, in product words>

- <who notices>: <what changes for them>
- ...
- Defaults: <on or off by default, for which organizations, who can switch it and where>
- Left out: <who or what this deliberately does not cover>
- Net new: <each new setting, page, notification type or flow it adds, and the existing one it sits beside, if any; "nothing: it builds on what exists">
- Data changes: <each new table or column: its name and what it holds; "none" when nothing new is stored>
- Shipping: <open/draft/merged; what must deploy first; anything that must merge before or after it>
```

Rules:

- Twelve bullets at most, the Data changes line included. One sentence each, under about 25 words. Rank by how many people notice it, carriers and customers first.
- Write about people and what they experience: carriers, reps, admins, the broker, the team. Say what they see, receive, can do, or no longer get.
- Quote customer-facing copy exactly when the PR adds or changes it (an email line, a message, a button label). Keep numbers, timings and limits as the PR states them.
- Net new is what the PR adds that did not exist in any form, in product words (`Reuse before you build` in `~/.agents/AGENTS.md`): a setting, a page, a panel, a notification type, an email, a flow. When an existing one does a similar job, name it, so the reader sees there are now two. Something that widens what exists is not net new.
- Data changes is the one place a table or column is named: every table and column the PR's migration adds (or removes), in backticks with a few words on what it holds, one bullet each when there are several. Indexes, constraints and type changes are left out, and so is a value stored in an existing settings record, which is not a new column. Read it from the migration in the diff, not the PR body.
- Elsewhere, no file paths, function or class names, table or column names, migrations, metrics, tests, PR internals, or code. Say "the escalation email", not the renderer.
- No jargon; spell out acronyms the first time. A change with no visible effect gets one bullet saying so in a few words (for example "notification emails that fail to send now retry"), or is left out if nobody would notice.
- A PR that carries several tickets gets one bullet per ticket's change, each starting with what it is, not the ticket key; the ticket keys go in the Shipping line.
- Never add benefits the PR does not deliver, and never soften a limit the PR states. Mark anything inferred rather than read with "(inferred)".

## How it works (the flowchart)

A flowchart of the design the PR changes, for a reader who will never open the code: what sets it off, what is checked, what happens on each path. It is a Mermaid diagram that reads top down (`flowchart TD`), written as text in the record and drawn by `render.py`. Draw it when the PR adds or changes a decision or a sequence (who is told what and when, what the agent does on a kind of message, what happens when a step fails). Leave it out when there is no flow to show: new copy, a new column, a speed-up, a refactor.

```
flowchart TD
  need("Something needs a rep") --> write["Envoy writes the notification"]
  write --> has{"Does the rep have a browser with alerts on?"}:::new
  has -->|No| bell("Bell only")
  has -->|Yes| push["Envoy sends it to the browser's push service"]:::new
  push --> popup("The browser shows the pop-up"):::new
```

- Product words only, as in the bullets: no file, function, table, queue, task or tool names, in a label or a step's id. "Ellie holds the offer for the team", never the method that does it.
- One shape per kind of step, every label in double quotes: a rounded box `("…")` for what sets the flow off and for where a path ends, a box `["…"]` for something that happens, a diamond `{"…"}` for a check, written as a question a person could answer, with each way out labelled by its answer (`-->|Yes|`). Each label is under about ten words.
- Mark what the PR does to each step against the product today: `:::new`, `:::changed`, `:::removed`. Unmarked steps already work this way and are there for context; keep only as many as a reader needs to place the change, about twelve steps in all.
- Never set colours, fonts or direction: no `classDef`, `style`, `linkStyle`, `click` or `%%{init}%%` line, and nothing but `flowchart TD` on the first line. The renderer refuses them, so every record's flowchart looks the same.
- Add the flow as it was (`before`) only when the PR replaces a path, and only as much of it as the comparison needs.
- The caption is one sentence saying what the picture shows.

## What it looks like (real screenshots)

Whenever the PR, or a sibling PR for the same ticket, changes something a person sees, the record shows the actual screen, rendered by the PR's own code. Never draw a mockup or recreate a screen in HTML and present it as the UI; a screen that could not be captured is listed under "Not shown", with why.

Pick the screens from the diff and the ticket: every page, panel, dialog, setting, card or state the change adds or alters (a new toggle, the empty state, the error, the state after a click), each captured in the state that shows the change. One screenshot per change, scoped to the part that changed (the panel or dialog, not the whole window) unless the layout itself is the change. When the screen existed before, capture it at the PR's base too, so the record shows before and after side by side.

Capture each one the way the Capture section of `~/.agents/skills/screenshots/SKILL.md` says (web, chat-ui, extension and backend emails; throwaway checkouts of the PR's head and base, never a mockup), saving the PNGs to the record's `shots/` folder. When that skill already captured the PR's current head (`~/.agents/state/screenshots/<repo>-<pr>/`, or the ticket's `Screenshots: <repo>#<pr> at <sha>` comment, each image downloaded with `curl -L`), copy those instead of capturing again. Two kinds it handles differently here:

- Extension changes nothing on a page can show (a desktop notification banner, the toolbar icon or its badge): use the screenshots in the PR body or comments (download each with `curl -L -H "Authorization: token $(gh auth token)" <url>`), else list it under "Not shown". The sidebar and popup are captured like any other screen, through that skill's extension steps.
- Emails the backend sends: the Backend emails steps in that skill. A plain-text message (a carrier-facing text, an email's plain-text body) goes in the record's `messages`, quoted exactly.

Label every screenshot with where it is ("Load Details › Offers, a held offer"); the page marks them "example data".

## The database (when the PR has a migration)

Only backend PRs carry migrations; for a ticket, draw each of its backend PRs. No migration: leave `database` out and the record says "No database changes".

- The migration: the files the PR adds or changes under `alembic/versions/`, the `upgrade()` function only.
- Per table it touches: new (`op.create_table`), dropped (`op.drop_table`), or existing with columns added (`op.add_column`) or removed (`op.drop_column`). Per column: name, type, required or optional (`nullable`), its server default, and what it points at (`sa.ForeignKey`).
- The model class for each table at the PR head (the SQLModel `table=True` class whose `__tablename__` matches): the existing columns around the new ones, and what each new column holds, from its `Field(description=...)`, its comment, the code that writes it, the PR body or the backend `CLAUDE.md`. A JSON column's settings model gives the keys it holds, their values and defaults. Say it in a few plain words; mark a meaning you guessed "(inferred)".
- A new table lists every column; an existing table its id, the new columns and the columns they sit beside or point at, with the rest counted. `counts` reads like "2 new tables · 5 new columns · 1 column removed".
- A backfill script the PR adds under `scripts/database/` that fills a new column for old rows: name it on that column, since until it runs old rows read the server default or nothing.
- Leave out indexes, constraints, renames, type changes and enum values, except the closing `also` line counting them ("also: 2 indexes, 1 enum value"). Something the migration deliberately leaves for a later release (a column kept so older servers keep working) gets one line too.

## The record and its versions

The record is `~/.agents/state/impact/<key>/record.json`, in the shape `record.md` (beside this file) gives. It is the only thing written by hand: the layout, the colours, the flowchart's drawing and the PDF belong to `render.py` and `page.css`, so every record looks the same. Never write or edit the page's HTML or CSS.

- No record yet: write it whole as version 1. Its trigger says why it exists: "Pull request opened" from `/pickup`, else what was asked ("Written for review").
- A record exists: work out the words, flow, screens and database again from the code, then compare with the record, part by part. Nothing a person would notice differs: change nothing and draw nothing; say "unchanged at v<n>". Otherwise edit the record to the current picture and add one version:
  - `trigger`: what caused it, in a few words a teammate would recognise: "Review round 2 (Steve, Myles)", "Fix: the checker flagged a correct email", "Scope: Michelle asked for the lane", "Rebased onto ENG-2868".
  - `changes`: one line per difference, `Added`, `Changed` (old → new in a few words) or `Dropped` (with why: "decided against", "now matches production"). A dropped line leaves the record; the version's `changes` is where it stays on file.
  - Every line, screenshot or message the version added or reworded gets `since` (the version's number) and `mark` (`new` or `changed`), with `==…==` around the words that changed when only part of a line did.
  - `prs[].state` and `head`, and the version's `heads`, are the PRs as they stand now.
- A record whose PRs have all merged, run once more, gets its closing version ("Merged", one `Changed` line saying where it merged). After that it is not changed again.
- Versions are never rewritten or removed: a mistake in an earlier version is corrected by the next one.

Then draw it: `python3 ~/.agents/skills/impact/render.py ~/.agents/state/impact/<key>`. It writes `impact.html` (the page), `<key>-impact-v<n>.pdf` (the same page in dark, one tall page) and `versions/v<n>.json`. A refusal lists what is wrong with the record: fix the record and run it again.

## Hand it over

For Aakif, in Claude Code: publish `impact.html` as his private page (the Artifact tools, from the file on disk; update the same one on a later version and keep its slug in the record as `artifact`). That link is for him alone and is never posted anywhere.

For everyone else, on pull requests Aakif opened whose ticket is known, after every new version:

1. Upload the PDF with the Linear tool's `prepare_file_upload` (`application/pdf`, the exact size from `stat -f%z <file>`), then straight away `curl -sS -o /dev/null -w '%{http_code}' -X PUT --data-binary @<file>` to `uploadRequest.url` with every header in `uploadRequest.headers` sent verbatim (the signed URL dies after 60 seconds; anything but a 200 means prepare it again). Save the link it returns on the version as `pdf`, so the next version's history links back to this one.
2. One comment on the ticket, updated in place (find it with `list_comments` by its first line, then `save_comment` with its `id`; without one, create it). A comment needs no approval.

```
Impact: <KEY> v<n> (envoyai-backend#3320 at <head, 12 characters>, envoyai-web#1088 at <head>)

<the one-sentence summary>

[Impact record v<n> (PDF)](<link>): <trigger>. <what changed, in one line; "First version." for v1>

Earlier versions: [v2](<link>) Review round 1 (Kaushik) · [v1](<link>) Pull request opened
```

3. Each PR's body gets an `## Impact` section, replaced in place (up to the next `## ` heading) or added above `## Screenshots`, else above the attribution line. Write it with `gh pr edit <pr> --body-file <file>`; nothing else in the body changes.

```
## Impact

<the one-sentence summary>

What this delivers for carriers, reps and admins, how it works, screenshots and database changes: [impact record v<n> (PDF)](<link>), with every version on [<KEY>](<comment url>). v<n>: <trigger>.
```

4. Copy the PDF to `~/Downloads/pr-impact/` (removing that record's older PDFs there), for when Aakif wants the file itself on GitHub.

A PR with no ticket, or a client whose Linear tools are read-only: steps 1 to 3 are skipped, the PDF is in Downloads, and the report says the PR does not link it yet.

## Report

In chat: the one-sentence summary; the bullets, cut to the five that matter most (on a new version, only what changed, one bullet each, starting Added, Changed or Dropped); and one line each for:

```
record: <KEY> v<n> (<trigger>) | unchanged at v<n>
shows: <what the record carries, e.g. "the hold flow, before/after of the Offers panel and the award email, 2 new columns">
page: <his private page link>
pdf: <path> · on the ticket: <comment url> · linked from #<pr>[, #<pr>] | not posted: <why>
```

`text` mode gives the summary and bullets only. Called from `/pickup`, `/address-review` or `/fix`, the report is the `record:` line alone, folded into that skill's own report.

Without Chrome nothing can be drawn (it draws the flowchart and prints the PDF): the record is still written, and the report says so. Without an Artifact tool, only his private page is skipped. The first flowchart on a machine downloads Mermaid once, then needs no network. The database as a text diagram, for chat or a question's preview:

```
offer  (existing table, +2 columns)
  + held_at               timestamptz       optional   when the offer was held for the team to decide
  + accepted_by_user_id   uuid → user.id    optional   who accepted it
    id, load_id, carrier_id, status … 30 other existing columns
```
