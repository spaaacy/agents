---
name: investigate
description: Diagnose what happened on a Linear ticket (a bug report, a customer complaint, "the agent did X") from the evidence - the ticket and its screenshots, the production records, logs, and the code as it ran - and explain it in plain words a non-engineer follows. Read-only; it fixes nothing, proposes no build, and asks no go. Use when the user says investigate, diagnose, look into, dig into, or "what happened" on a ticket, or points at a ticket and asks why something happened.
---

Target: `$ARGUMENTS`.
- A Linear key (`ENG-1234`) or URL: that ticket. Read it yourself; the user never has to say what it says.
- A link from the app (a load, a call, an email thread), a Slack link, or a few words ("Ellie quoted a rate to a carrier who said no"): start there, and find the ticket if one exists.
- Nothing: the ticket this conversation is about (`Shared skill arguments` in `~/.agents/AGENTS.md`).

Flow: standalone and read-only. It ends with the report, then stops. No worktree, no code edits, no eval runs, no PR, no Linear ticket, comment or state change, no Slack post, no fix plan, and no question offering to build, fix or post. Building is `/pickup`, which the user runs when they want it. A burst of Datadog alerts is `/on-call`'s job, not this one's.

Never: write to a database (production is read through `pg-readonly` only), run `az`, flip a feature flag or an organization's setting, or send anything to a customer, carrier or driver.

## 1. Read the ticket

- Through the Linear tool: the issue (title, description, labels, project, who filed it, when), every comment (`list_comments`), attachments and relations. Open every image (`extract_images` on the description and on each comment body): a screenshot is often the only place the actual words, numbers and times are.
- Pull out every pointer: app links (`/app/loads/<id>`, calls, email threads), load numbers, carrier and customer names, times, quoted words.
- Related tickets: its relations, and a `list_issues` search on the key words and the customer. A duplicate, an earlier fix, or an open ticket on the same thing changes the answer.
- Write down the claim: what the reporter says happened, and what they expected instead. The report checks it.

## 2. Find the records

- Production through `pg-readonly` (staging only when the ticket is about staging). `describe_table` before guessing a column. Find the organization and the thing the ticket is about (the load, the email thread or call, its messages in order, offers, escalations, notifications, check-ins). Message bodies are often HTML: strip the tags and cut the quoted history to see what the person actually wrote.
- Logs around that time in Datadog: the session's Datadog tools (read-only; load their skill guide first), or with none, `set -a; . ~/dev/envoyai-backend/monitoring/.datadog.env; set +a` and the API (fields sit under `@extra.*`). Errors, and for the email agent the `LLM prompt served` line for the conversation. Never print the keys.
- The code as it ran then: `git -C ~/dev/envoyai-backend fetch -q origin production development`, the production deploy live at that time (`gh run list -R envoy-ai/envoyai-backend --workflow deploy --limit 20 --json createdAt,headSha,conclusion`), read with `git show <sha>:<path>`, never by switching a checkout. Read the backend `CLAUDE.md` section for the subsystem first: it usually names the rule involved.
- When what the person saw is a screen: `envoyai-web`, `envoyai-chrome-plugin` or `envoyai-chat-ui` at the version that was deployed.

## 3. Rebuild what happened

- A timeline in order, each step with its time and who or what did it: the customer's people, the carrier or driver, the AI agent, a sync, a scheduled job. Times in the zone the reporter saw (their screenshot), else Pacific.
- Find the first step that went wrong; everything after it is fallout. Say which kind it is:
  - the AI agent misread or chose wrong: show what it was given and what it did (the record it wrote, the reply it sent);
  - the code did the wrong thing: the rule, and where it lives;
  - the data it was given was wrong or missing: which source or sync;
  - a setting, or the customer's own setup;
  - an outside service failed;
  - it worked as designed, and the design is what the reporter disagrees with.
- Prove it from the records, not from how the code reads. What you cannot prove is "not shown", with what would show it.

## 4. How big is it

- The same thing elsewhere: query the same pattern across every organization over the last 90 days, with counts, which customers, and a fair comparison when there is one (for example "2 of 2 bare replies misread, 6 of 6 with more words read right"). Re-run any surprising number before believing it.
- Still happening, or stopped: check what merged and deployed since (`gh pr list -R envoy-ai/envoyai-backend --state merged --search "<words>"`).
- What it left behind: a booking that should not stand, a message the carrier got, a notification, a wrong number on a dashboard. Leftovers someone has to clean up by hand are part of the answer.
- Whether the ticket's own description is right. When the real problem differs from what was reported, say so plainly.

## Report

Chat only: no page, file or doc.

First line: what happened, in one sentence the person who filed the ticket would follow, for example "Ellie read the carrier's 'No cap' (no capacity) as a yes, told them $795 works and held the offer for the team, then took it back when they said no capacity".

Then at most eight short bullets, picked from:
- what happened, step by step, with times (two to four bullets);
- why: the first thing that went wrong, and its kind;
- how often, and who else, with the numbers;
- what it left behind that someone may need to fix by hand;
- where the ticket's framing is off, when it is;
- what was not checked.

The words:
- Plain English. The reader may not code: say what a thing does, never its table, field, function or prompt name. No ids unless someone would paste one (a load number is fine, an internal id is not).
- Numbers and times stated straight. Quote a customer's, carrier's or driver's words only as far as needed to show the fault (a few words), never an address or a phone number.
- No fix plan, no options, no "want me to...", and no question at the end. When it helps the picture, the last bullet may say in one line which part of the product the fault sits in.
- In the chat voice (`Voice` in `~/.agents/AGENTS.md`), unless the user is in the middle of an incident.
