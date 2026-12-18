# The impact record

One folder per record, `~/.agents/state/impact/<key>/`, where `<key>` is the ticket (`ENG-2778`) or, for a pull request with no ticket, `<repo>-<number>` (`envoyai-web-1125`). It holds:

- `record.json`: the words and facts, in the shape below. This is the only file an agent writes by hand.
- `shots/`: the screenshots the record names.
- `impact.html`, `<key>-impact-v<n>.pdf`, `versions/v<n>.json`: written by `render.py`. Never edit them.

`python3 ~/.agents/skills/impact/render.py ~/.agents/state/impact/<key>` draws it. A record it cannot draw is refused with every problem listed: fix the record, never the page.

## Shape

```json
{
  "key": "ENG-2778",
  "title": "Desktop alerts reach a rep with Envoy closed",
  "summary": "One sentence: what it delivers, in product words.",
  "ticket": {"key": "ENG-2778", "url": "https://linear.app/envoyai/issue/ENG-2778"},
  "prs": [
    {"repo": "envoyai-backend", "number": 3320, "url": "https://github.com/envoy-ai/envoyai-backend/pull/3320",
     "state": "open", "head": "7e979391c2aa"}
  ],
  "changes": [
    {"who": "Reps", "text": "What changes for them, one sentence."},
    {"who": "Reps", "text": "A line version 3 reworded: ==the changed words==.", "since": 3, "mark": "changed"}
  ],
  "defaults": "On or off by default, for whom, who can switch it and where.",
  "left_out": "Who or what this deliberately does not cover.",
  "net_new": "Each new setting, page, notification type or flow, or: nothing, it builds on what exists.",
  "data_changes": ["`notification_devices`: what the table or column holds."],
  "shipping": "Open, draft or merged; what must deploy or merge first.",
  "flow": {
    "caption": "One sentence saying what the picture shows.",
    "before": [],
    "after": [
      {"kind": "start", "text": "Something needs a rep", "note": "an escalation, a held offer"},
      {"kind": "step", "text": "Envoy writes the notification"},
      {"kind": "check", "text": "Does the rep have a browser with alerts on?", "state": "new", "branches": [
        {"label": "No", "steps": [{"kind": "outcome", "text": "Bell only"}]},
        {"label": "Yes", "steps": [{"kind": "outcome", "text": "The browser shows the pop-up", "state": "new"}]}
      ]}
    ]
  },
  "screens": [
    {"label": "Profile › Notifications, desktop alerts", "before": "shots/1-alerts-before.png",
     "after": "shots/1-alerts-after.png", "note": "Optional sentence under the pair."}
  ],
  "messages": [{"label": "Pop-up in a signed-out browser", "text": "The exact words a person reads."}],
  "database": {
    "counts": "1 new table · 8 columns",
    "revision": "20261204_eng2778_notification_devices",
    "tables": [
      {"name": "notification_devices", "state": "new", "other_columns": 0, "columns": [
        {"name": "user_id", "type": "uuid", "required": true, "default": null, "points_at": "users.id",
         "state": "new", "holds": "Whose browser this is."}
      ]}
    ],
    "links": ["notification_devices.user_id → users.id"],
    "also": "also: 1 unique index"
  },
  "not_shown": ["A screen that could not be captured, and why."],
  "versions": [
    {"n": 1, "date": "2026-12-04", "trigger": "Pull request opened", "heads": {"envoyai-backend": "e70ab4eda208"}},
    {"n": 2, "date": "2026-12-07", "trigger": "Review round 1 (Kaushik)", "heads": {"envoyai-backend": "7e979391c2aa"},
     "changes": [{"kind": "Changed", "text": "What is different, in a few words."}]}
  ]
}
```

## Rules the renderer holds

- Required: `key`, `title`, `summary`, `prs`, `changes`, `shipping`, `versions`. `flow`, `screens`, `messages`, `database` and `not_shown` are left out, or `null`, when there is nothing to show; a record with no `database` reads "No database changes."
- `prs[].state`: `draft`, `open`, `merged` or `closed`. `head` is the commit the record was written at.
- Text may use three marks and nothing else: `` `code` `` (only for a table or column name), `[a link](https://…)`, and `==words==` around the words a version changed.
- `versions` are numbered 1, 2, 3 in order; `date` is `YYYY-MM-DD`; every version after the first lists its `changes`, each `Added`, `Changed` or `Dropped`.
- A line, screenshot or message a later version added or reworded carries `since` (that version's number) and `mark` (`new` or `changed`). The page marks only what the newest version touched, so older marks need no clearing: leave them.
- `flow` steps: `start` (what sets it off), `step`, `check` (a question, with two or more `branches`, each a `label` and its own `steps`), `outcome` (where a path ends). `state` (`new`, `changed`, `removed`) says what the pull request does to that step compared with the product today; it is not a version mark. At most 4 paths side by side. `before` is given only when the change replaces a path, and holds just enough of the old flow to compare.
- Two keys are bookkeeping, filled in after a version is handed over: `versions[].pdf` (the posted PDF's link, which later versions' history links back to) and a top-level `artifact` (`slug`, `url`: Aakif's private page, updated in place).
- `screens[].before` is left out for a screen that did not exist. Files are named relative to the record's folder.
- `database.tables[].state`: `new`, `existing` or `dropped`; a column's: `new`, `existing` or `removed`. A new column says what it `holds`. An existing table lists its id, the new columns and the columns they sit beside, with the rest counted in `other_columns`.
