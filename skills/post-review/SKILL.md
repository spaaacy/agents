---
name: post-review
description: Turn the most recent /review into a GitHub PR review (one summary comment plus inline comments), and post it. Running the skill is the go; it does not ask again.
---

Target: the PR number or URL in $ARGUMENTS, else the PR the most recent /review in this conversation was run on. This needs a completed /review report in the conversation, including one loaded by /review from its saved record; if there is none, say so and stop (do not run one silently).

Everything drafted here is read by another engineer on GitHub, so it is plain professional English regardless of any chat voice. Short, direct, no jargon, no severity theater, no "I verified by reading X", no restating the diff back to the author.

Flow: `/review` found the findings; this posts them. The PR author's next step is `/address-review <pr>` (verify, then fix), then `/verify-fixes <pr>` in a fresh conversation; say that in the last line after posting. The same one-review posting shape (`gh api .../reviews --input review.json`, `COMMENT` only) is what `/verify-fixes` uses for its summaries, so a reader sees one voice across the whole review.

## Before drafting: avoid duplicates

Read the PR's existing reviews and comments before posting. Compare the reviewed head and substantive result: `<!-- review-skill head=<sha> -->` identifies a prior skill review; a `<!-- slack-pr-review:` review uses its `commit.oid`. If an existing review or comment already covers the same head and result, link it and stop without another post. A local review record alone is not a duplicate. New substantive findings can warrant another review on the same head; rewording the same result cannot. If a posting attempt has an uncertain outcome, re-read the PR before retrying. Apply this check separately to every targeted PR, including clean reviews.

## Step 1: draft

Build the review from the findings, then go straight to step 2; running this skill is the go to post. The posted review is shown in the chat after.

**Summary comment** (the review body), 3 to 6 sentences and never more. Count them before the draft is done; when over, cut from the bottom: the reader acts on the inline comments, the summary only tells them where to start.
- Line one: the call, and it is about the code. "Ready once the two items below are fixed." / "Needs a rethink on X before the rest is worth polishing." / "Looks good, two nits." A review whose only open items are ticket notes, questions or nits opens with "Looks good", never with "Ready once the ticket ...".
- The one thing that matters most and what it does to a user, carrier, customer, or on-call engineer.
- The review's **Ticket notes** get one sentence between them, after the findings: "ENG-2566 still asks for a CSV export; the description explains why it was cut, so the ticket needs that line trimmed." A difference between ticket and code that nothing records is a finding and is written as one.
- Close with what to do first. Polish gets one sentence that names at most three items ("Nits inline: a, b, c."); any more are counted, not listed ("plus two smaller doc nits").
- Leave out what the author cannot act on: CI status, which tests the review ran or could not run, and checks that are red for reasons outside the PR. A **Not verified** item earns a sentence only when the call depends on it ("I could not run the browser tests, so the dialog closing is unconfirmed").
- A follow-up review says so up front: it covers the commits since the earlier review (link that review when it was posted), and only the new findings are inline. An earlier finding the new commits fixed gets a few words, never a comment.
- A second look (the review has **Earlier findings**) opens with their count: "All three findings from the earlier review are fixed." / "Two of the three are fixed; the timeout message still tells the rep to check a saved result that does not exist." A finding that was withdrawn is said plainly in a clause ("the bulk-extension timeout was wrong: the backend refuses more than one load there"). One that still stands gets one inline comment on the line as it is now; fixed ones get no comment.
No headers, no tables, no severity counts. The body's last line is `<!-- review-skill head=<sha> -->`, with the full sha from the review's **Reviewed at** line: it is invisible on GitHub and tells the next `/review` what was already reviewed.

**Inline comments**, one per Blocking and Should fix finding, anchored on the exact line from the review:
- 1 to 3 sentences. Start with what breaks and for whom, then the fix in a few words. A suggestion block only when the fix is a self-contained few-line change.
- Prefix with `Blocking:` or `Should fix:` and nothing else. Polish items become one-line `Nit:` comments only when they have a line and are worth the author's click; otherwise they live in the summary sentence.
- The review's **Questions** become `Question:` comments on the line they are about, one or two sentences: what could not be established and what would settle it. A question asks; it never tells the author to change something.
- A comment that asks only for paperwork (bring the ticket up to date, add a line to the description) is never `Blocking:`.
- Merge findings that point at the same line into one comment.
- Anchor lines must be in the PR diff. Check with `gh pr diff <pr>`; if the review's line is not in the diff, move the comment to the nearest changed line in that file. A finding with no changed line near it (a doc elsewhere the change made stale, a file that should exist) goes under the summary as a bullet: `path:line`, then one sentence. At most five such bullets; they do not count toward the summary's sentences. Never post a comment on an unchanged line.

The review's shape, shown in the chat afterwards with its URL:

```
Summary
<body>

Inline
<path>:<line>  <comment>
...
```

## Step 2: post

Post as ONE pull-request review so the summary and inline comments arrive together, using `gh api` with a JSON file:

```
gh api repos/{owner}/{repo}/pulls/{number}/reviews --input review.json
```

with `{"event":"COMMENT","body":"<summary>","comments":[{"path":"...","line":N,"side":"RIGHT","body":"..."}]}`. Write the JSON to the scratchpad, never inline on the command line. Use `event: COMMENT`, never APPROVE or REQUEST_CHANGES; the human decides that. If GitHub rejects a comment line (422), drop that comment into the summary as a bullet and retry once. Then print the review URL from the response and one line: the author works it with `/address-review <pr>`. It posts under the user's own GitHub account.
