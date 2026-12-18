---
name: review
description: Pre-PR self-review of a branch or PR. Product regressions and unrequested behavior changes first, then verified engineering findings ranked by blast radius. Run again on a PR it already reviewed, it reviews only what changed since (a follow-up review); `full` reviews everything again. Once the report is out, posts it with /post-review, including clean reviews, unless it would duplicate an existing review or the user asked not to post.
---

Review $ARGUMENTS. A PR number or PR URL means `gh pr view` + `gh pr diff` (both accept either form); a branch name is diffed against the repo's default branch; nothing means the PR or branch this conversation is about (`Shared skill arguments` in `~/.agents/AGENTS.md`), else the current branch against its base, including uncommitted changes. A target this skill reviewed before gets a follow-up review of what changed since (step 0); `full` in the arguments reviews the whole change again. Read-only on the code: never edit. Writes are limited to the review record and posting the completed review (below).

Two readers use this. Usually it is the author's own review before the PR goes up: the reader wrote the code with AI assistance and is worried about product changes slipping in unnoticed, so be blunt, lead with behavior, and never soften a finding because the author is the reader. It is also run on a teammate's open PR (the Slack review bot, or a PR Aakif was asked to look at): the findings are then read by that author on GitHub, the PR description counts as part of what was asked (step 2.2), and the **Merge** line reads "Ready to merge", never "Ready to open".

The code under review was usually written by another provider's model (what Claude writes, Codex reviews, and the other way round: Aakif's standing practice). That is the point of the review: judge the change by the repo's rules and by what breaks in production, never by how you would have written it, and never pass a claim because the author states it confidently. A style you would not have chosen is not a finding; an unchecked claim is.

Flow: `/pickup` produced the branch; this is the first look at it, and each later run looks only at the commits that landed after the last one. Its output feeds `/post-review` (puts it on the PR as one review), which this skill runs once the report is out, even when it found nothing, unless the user asked not to post or the review would be a duplicate. Findings the author fixes on the branch go through the ordinary edit-test loop; a finding about agent behaviour with no scenario is fixed under the "Measure" section of `~/.agents/skills/fix/evals.md`. Once reviewers comment, the author's side is `/address-review`, and `/verify-fixes` checks that round. This skill never fixes anything.

## 0. First review or follow-up
Unless the arguments say `full`, find the last review this skill did of the target. Two places hold it:
- The record this skill keeps: `~/.agents/state/review/<owner>-<repo>-<pr number>.jsonl`, one JSON line per review, newest last. A branch with no PR uses `<owner>-<repo>-<branch, / replaced by ->.jsonl`; for a PR, read its branch's file too, since a review from before the PR opened counts.
- The PR's own reviews: `gh pr view <pr> --json reviews`. A review whose body holds `<!-- review-skill head=<sha> -->` was posted by `/post-review` and reviewed that sha; one holding `<!-- slack-pr-review:` was posted by the Slack review bot and reviewed its `commit.oid`.
The newest of these, by time, is the last review and its head the last reviewed head. Nothing found: a first review, straight to step 1.

Otherwise work out what is new since that head:
- Make sure the commit is here: `git rev-parse --verify <sha>^{commit}`, else `git fetch origin <sha>`. If it cannot be had (rewritten away and no longer served), do a full review and say why in the first line.
- Same head as now, and for a branch review no uncommitted changes: say "Nothing new since the review of <short sha> on <date>. `/review <target> full` reviews it all again." Do not re-review or append another record. If the completed report exists only locally and the PR is open, load it and follow Then post below; otherwise link the existing review and stop. An explicit request not to post still takes precedence.
- The last head is an ancestor of the current one (`git merge-base --is-ancestor`) and no merge commit sits between them (`git log --merges <old>..HEAD` is empty): the new work is `git log <old>..HEAD` and `git diff <old>..HEAD`.
- Otherwise the branch was rebased, force-pushed or had its base merged in: `git range-diff <merge-base of base and old>..<old> <merge-base of base and HEAD>..HEAD`. Commits marked `>` (new) or `!` (changed; the patch difference shows how) are the new work, and `=` commits were reviewed already. Commits the base brought in are not the PR's and are not reviewed, but a merge commit's conflict resolutions are (`git show --remerge-diff <merge>`). If the two sides cannot be paired (a squash), do a full review and say why.
- In a branch review, uncommitted changes are always new. Uncommitted work an earlier review saw is reviewed again once it is committed.

Read the last review's findings too: the record's `report`, or the posted review's body plus its inline comments (`gh api repos/{owner}/{repo}/pulls/{n}/reviews/{id}/comments`; when that read is refused, the body alone).

A follow-up runs steps 1 to 4 over the new work only:
- Context is the same: the ticket and the whole PR, because new work is judged in its context.
- The behavior ledger, intent and findings cover only what the new work changes or breaks. A finding can sit in code the new work did not touch, when the new work is what breaks it.
- Earlier findings are not reported again. When the new work touches one, say in one line whether it now looks fixed or still stands; checking every earlier finding is `/verify-fixes`'s job.
- Anything the last report listed under Not verified that the new work touches is checked now, or listed again.

**Second look.** When the request says the author has answered the earlier review (the Slack review bot says so once the author replies and pushes), the follow-up also settles every finding of that review, whether or not the new work touched it. Read each finding beside the author's reply and the code as it is now, and give it one verdict: fixed, fixed another way, still stands, declined for a reason that holds, declined for a reason that does not hold, or withdrawn (the reply showed the finding was wrong: say what it got wrong). Check the reply against the code or a test run; never take its word. These go under **Earlier findings**, one line each, in place of "Earlier findings touched". Only a finding that still stands, or a decline that does not hold, is carried into this review's findings.

## 1. Context
Find the ticket (Linear key in the branch name, commits, or PR body) and write down in one paragraph what was asked. What was asked is the ticket as it stands today: its description, its comment thread (a later comment can change the ask) and, for an open PR, the PR description, which is where a deliberate departure from the ticket is usually written down. Read the whole diff, then the code around it: callers and callees of every changed symbol, the tests covering them, sibling code that solves a similar problem (the baseline for "how this codebase does it"), and git log on the touched files. Read the rules: the repo's file under `repos/` next to this skill, named after the origin remote's repository (`basename -s .git "$(git remote get-url origin)"`, e.g. `repos/envoyai-backend.md`; this works from a linked worktree too), a `REVIEW.md` at the repo root if one exists, and every `CLAUDE.md` from the root down to the changed paths. No `repos/` file for this remote is fine; do not create one. Check the branch merges cleanly against its base.

**A large diff is reviewed in parts.** Over about 1,500 changed lines or 30 changed files, one pass over the diff misses things: the bugs a second reviewer finds on a large PR are mostly in files the first review never opened. List the changed files (`git diff --stat`), group them into areas (a package, a feature, a client surface), and take the areas one at a time. In each area, read every changed file that a person wrote in full, not only its hunks, then its callers and its tests, and write the area's candidates down before moving on. After the last area, make one pass across all of them for what no single file shows: locks and the order they are taken in, transaction and commit boundaries, retry and attempt budgets, state machines whose transitions changed, and anything two areas now both write. Generated files, lockfiles, snapshots and goldens are only checked for having been regenerated. An area that did not get a full read is named under **Not verified**: the size of a PR never shrinks the review silently.

## 2. Product review (report these first)
In this priority order:

1. **Unrequested behavior change.** Build a ledger of every observable behavior the diff changes: defaults, thresholds, conditions, ordering, removed branches, changed return values, changed error handling. For each, mark it INTENDED (traceable to the ticket) or UNREQUESTED. A "cleanup" that changes what a user, carrier, or client sees is unrequested. This ledger is the most important output of the review.
2. **Intent match.** Does the diff fully deliver the ticket? Name every gap first, then any scope beyond it. Every hunk should trace to the ask. A difference between the ticket's text and the code is one of two things. Written down (the PR description, a ticket comment or a linked decision says what changed and why): a recorded decision, not a gap. It goes under **Ticket notes** as one line, so someone brings the ticket up to date, and it is never a finding, however old the ticket's wording. Written down nowhere: a gap, and a finding. Where the ticket itself leaves a point open ("confirm before building") and nothing records the answer, that is a question for the author, not a defect in the code.
3. **Rollout risk.** Migration ordering and fresh-chain safety, deploy atomicity, what happens mid-deploy and on rollback, feature gating, cross-repo deploy order, backfills on existing rows. A backfill script with no runbook ticket linked in the PR body (`Working style` in `~/.agents/AGENTS.md`) is blocking: nothing else makes anyone run it.
4. **Human-facing copy.** Any change to spoken or emailed carrier text, UI strings, notifications, escalation cards, error messages. List each changed string and whether the ticket asked for it.
5. **Agent behavior drift.** Any change to prompts, tool docstrings, tool results, or entrypoint state assembly that shifts what the AI agent says or does. Each needs an eval scenario in the same PR, both polarities where relevant, and an adapter update if state assembly changed.
6. **Data semantics.** New columns or fields with ambiguous meaning, nullability that changes a read path, soft vs hard delete, audit rows, retention.
7. **Contract changes.** API response shapes, enum values, webhook payloads, realtime events, fields the frontend or extension reads. Name the consumer that would break.

## 3. Engineering review
In this priority order:

1. **Repo doctrine.** Quotable violations of the repo's `repos/<name>.md` rules / `CLAUDE.md`, and any rule sentence the change makes stale.
2. **Reuse.** Anything the diff adds that the codebase or the product already has (`Reuse before you build` in `~/.agents/AGENTS.md`): a new helper, module, table, setting, endpoint, component, page, notification type or flow that does the job of an existing one; logic copied where it could be called; a second home for a rule that already has one. Name the existing one with `path:line` and say why it fits. The other direction counts as well: a layer, base class, option or helper added for a single caller.
3. **Correctness.** Logic errors, edge cases, error and retry paths, transaction and concurrency boundaries, fail-open defaults, nullable misuse, unsafe casts, stringly-typed logic where a typed construct exists.
4. **Tests that would fail.** Changed behavior with no test that regresses if it breaks; pins that no longer test anything; mocks that make a test pass vacuously. Run the touched modules' tests whenever the checkout can (the repo's `repos/` file gives the command); a test that could not run is listed under Not verified with the error, not skipped silently.
5. **Mergeability.** Behind base, conflicts whose resolution would silently revert a sibling change, migration head forks.
6. **Observability.** A new failure mode with no log, metric, or monitor; whether tomorrow's incident on this code is diagnosable.
7. **Footprint.** Dead code introduced or orphaned (confirm with a call-site search), and anything built for a need the ticket does not have. Prefer deletion. This is polish and never blocks on its own.
8. **Docs currency.** CLAUDE.md, READMEs, generated API specs, and doc pointers made stale by the change.

## 4. Verify, then rank
Try to disprove every candidate against the actual code: read the callers, grep for usages, trace the path, run it when you can. Three kinds of claim are wrong more often than the rest, and each has its own proof:
- **Something is missing** ("nothing records X", "no caller checks Y", "it is never re-armed", "this test duplicates that one"). Run the search that would find it: the symbol, the metric or log name, the layer above or below that might already do it. Keep the search for **Verified by**. No search, no finding.
- **An input reaches this line** ("a bulk request from the extension times out here", "this exception stops the removal"). Name where it enters (the route, task, event or screen) and read every hop from there to the line for a validation, a guard or an exception wrapper that stops or changes it. A trigger that cannot be named end to end is a hypothetical.
- **Something already exists** ("this repeats X", "the Y setting already covers this"). Open the existing one and check it really fits: the same inputs, the same rule, the same people. One that would have to be bent, or would behave differently for the code or people already using it, is not a duplicate; say what it would take to widen it, or drop the finding.
When the checkout can run tests, a claim a few-line test would settle is settled that way, not by reading.

Drop anything you cannot confirm. A candidate that is plausible, failed its proof, and that the author could settle in one line may go under **Questions** instead; nothing else unconfirmed is reported. Do not report style, formatting, naming, anything the repo's linters or type checker already enforce, pre-existing issues the diff did not touch, or hypotheticals that need input the system never produces.

Severity is production blast radius, not how interesting the finding is:
- **Blocking**: an unrequested behavior change, a gap in the ticket's intent that nothing records (step 2.2), a rollout hazard, a doctrine violation the repo calls critical, or wrong behavior / data loss / security / tenant scoping.
- **Should fix**: a real defect that is self-limiting or needs a rare precondition. Say what makes it self-limiting. A second home for a rule, or a new setting, page or notification type beside an existing one that would do, is Should fix: two places to change that will drift. A small repeated helper is Polish.
- **Polish**: footprint, consistency, docs. Say plainly that it is polish. Cap at five, count the rest.
If a severity rests on something inferred rather than checked, say what it drops to if the inference is wrong.

A finding whose whole fix is paperwork (bring the ticket up to date, record a decision, add a line to the PR description, link a ticket) is never Blocking and never what the report leads with. It is a Ticket note, or Should fix when leaving it undone would mislead the next person (a deploy order nobody wrote down). The one exception is a backfill with no runbook ticket (step 2.3), which stays Blocking.

## Output
Open with one line: `<n> blocking · <n> should fix · <n> polish`, or "No blocking issues". A follow-up opens with `Follow-up on <old short sha>..<new short sha>: ` before it, then adds **New since last review** (one line per new or changed commit: short sha and subject) and, when the new work touched any, **Earlier findings touched** (one line each: fixed or still stands); a second look has **Earlier findings** there instead, one line for every finding of the earlier review with its verdict. Everything below then covers the new work only.

**Ask**: the ticket in one paragraph.

**Behavior ledger**: every observable change, each tagged INTENDED or UNREQUESTED, with `path:line`. Unrequested ones first.

**Intent**: delivered / partial / not delivered, gaps first, then scope creep.

**Ticket notes**: one line per recorded difference between the ticket and what shipped: what the ticket still says, what shipped, where the decision is written. Leave the section out when there are none.

**Findings**: Blocking / Should fix / Polish, product findings before engineering findings within each tier. Each:
- `path:line`: the issue, its trigger and consequence in one or two sentences. Fix: the smallest concrete change, or "delete". Verified by: what you ran or read; for a "missing" claim the search, for a "reaches this line" claim the entry point and the hops, for an "already exists" claim the existing one's `path:line`.

**Questions**: at most three, one line each: what could not be established and what would settle it. Leave the section out when there are none.

**Not verified**: tests not run (with the error), lint not run, assumptions inferred rather than checked, and any area of a large diff that did not get a full read.

**Merge**: Ready to open (on an open PR: Ready to merge) / Fix first / Rethink, one sentence why. Ticket notes and questions alone never make it Fix first.

**Reviewed at**: the full head sha the review read, plus "with uncommitted changes" when it read them. `/post-review` marks the posted review with it.

## Record it
Once the report is out, append one JSON line to the record file step 0 names (`mkdir -p ~/.agents/state/review` first): `{"reviewed_at": "<ISO time>", "repo": "<owner>/<repo>", "pr": <number or null>, "branch": "<head branch>", "head": "<full sha reviewed>", "base": "<base branch>", "base_sha": "<sha>", "kind": "full" or "follow-up", "since": "<last reviewed head or null>", "uncommitted": <true or false>, "report": "<the report as shown>"}`. Write it with a short script, never by hand-escaping the report on a command line. If the write is refused (an unattended run), go on without it: a posted review carries its head on GitHub.

## Then post
Once the report is out, find the open PR for the target (the PR reviewed, or the open PR for the reviewed branch: `gh pr view <branch> --json number,state`). Run `/post-review <target>` without another question, including when the review found nothing. Aakif's standing preference is to post reviews unless that creates a duplicate; an explicit request not to post overrides this default.

Before posting, follow `/post-review`'s duplicate check against the PR's existing reviews and comments. If the same reviewed head and result are already covered, link that review and skip another post. A local review record alone is not a posted review. For several PRs, check and post each separately. With no open PR there is nothing to post to: end with the review outcome and any first fix needed on the branch.
