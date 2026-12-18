#!/usr/bin/env python3
"""Impact record -> one page and its dark PDF, always in the same layout.

    python3 ~/.agents/skills/impact/render.py <record folder> [--no-pdf]

The agent writes only the words and facts (`record.json`, its shape is in record.md beside this file);
this script owns how they look, so every impact reads the same whoever wrote it. It writes, in the
record's folder:

- `impact.html`: the page, self-contained (screenshots inlined), in the viewer's light or dark theme.
- `<KEY>-impact-v<n>.pdf`: the same page in dark, one tall page, for the ticket and the PR.
- `versions/v<n>.json`: the record as it stood at that version, so every version stays readable.

A record it cannot draw is refused with every problem listed, never drawn half right.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
TEMPLATE = "ledger"
PAGE_WIDTH = 1280  # CSS pixels: the PDF page is as wide as the page is drawn
MAX_PAGE_HEIGHT = 18000  # a PDF page tops out near 200 inches; a taller record is cut into pages
MAX_FLOW_BREADTH = 4  # paths drawn side by side; more than this runs off the PDF page
CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)
REPO_NAMES = {"envoyai-backend": "backend", "envoyai-web": "web", "envoyai-chrome-plugin": "extension",
              "envoyai-chat-ui": "chat-ui"}
PR_STATES = ("draft", "open", "merged", "closed")
MARKS = ("new", "changed")
FLOW_KINDS = ("start", "step", "check", "outcome")
FLOW_STATES = ("new", "changed", "removed")
DIFF_KINDS = ("Added", "Changed", "Dropped")
TABLE_STATES = ("new", "existing", "dropped")
COLUMN_STATES = ("new", "existing", "removed")


class RecordError(ValueError):
    """The record cannot be drawn; the message lists every problem found."""


# --------------------------------------------------------------------------- reading the record


def check(record: dict, folder: Path) -> None:
    problems: list[str] = []

    def need(where: str, obj: object, *keys: str) -> bool:
        if not isinstance(obj, dict):
            problems.append(f"{where}: must be an object")
            return False
        missing = [k for k in keys if not obj.get(k)]
        if missing:
            problems.append(f"{where}: missing {', '.join(missing)}")
        return not missing

    def one_of(where: str, value: object, allowed: tuple[str, ...], optional: bool = True) -> None:
        if value is None and optional:
            return
        if value not in allowed:
            problems.append(f"{where}: {value!r} is not one of {', '.join(allowed)}")

    need("record", record, "key", "title", "summary", "prs", "changes", "shipping", "versions")
    for i, pr in enumerate(record.get("prs") or []):
        if need(f"prs[{i}]", pr, "repo", "number", "url", "state", "head"):
            one_of(f"prs[{i}].state", pr["state"], PR_STATES, optional=False)
    versions = record.get("versions") or []
    for i, version in enumerate(versions):
        if need(f"versions[{i}]", version, "n", "date", "trigger"):
            if version["n"] != i + 1:
                problems.append(f"versions[{i}].n: versions are numbered 1, 2, 3 in order, got {version['n']!r}")
            try:
                date.fromisoformat(str(version["date"]))
            except ValueError:
                problems.append(f"versions[{i}].date: {version['date']!r} is not a YYYY-MM-DD date")
            for j, diff in enumerate(version.get("changes") or []):
                if need(f"versions[{i}].changes[{j}]", diff, "kind", "text"):
                    one_of(f"versions[{i}].changes[{j}].kind", diff["kind"], DIFF_KINDS, optional=False)
            if i and not version.get("changes"):
                problems.append(f"versions[{i}]: a version after the first says what changed (changes)")
    latest = len(versions)

    def marked(where: str, item: dict) -> None:
        one_of(f"{where}.mark", item.get("mark"), MARKS)
        since = item.get("since")
        if since is not None and (not isinstance(since, int) or not 1 <= since <= latest):
            problems.append(f"{where}.since: {since!r} is not a version of this record (1 to {latest})")
        if (since is None) != (item.get("mark") is None) and since != 1:
            problems.append(f"{where}: since and mark go together (which version touched it, and how)")

    for i, change in enumerate(record.get("changes") or []):
        if need(f"changes[{i}]", change, "who", "text"):
            marked(f"changes[{i}]", change)

    def flow(where: str, items: object) -> None:
        if not isinstance(items, list) or not items:
            problems.append(f"{where}: a flow is a list of at least one step")
            return
        for i, item in enumerate(items):
            here = f"{where}[{i}]"
            if not need(here, item, "kind", "text"):
                continue
            one_of(f"{here}.kind", item["kind"], FLOW_KINDS, optional=False)
            one_of(f"{here}.state", item.get("state"), FLOW_STATES)
            branches = item.get("branches")
            if item["kind"] == "check":
                if not isinstance(branches, list) or len(branches) < 2:
                    problems.append(f"{here}: a check has two or more branches")
                    continue
                for j, branch in enumerate(branches):
                    if need(f"{here}.branches[{j}]", branch, "label", "steps"):
                        flow(f"{here}.branches[{j}].steps", branch["steps"])
            elif branches:
                problems.append(f"{here}: only a check has branches")

    if record.get("flow") is not None:
        if need("flow", record["flow"], "caption", "after"):
            for side in ("after", "before"):
                steps = record["flow"].get(side)
                if steps is None and side == "before":
                    continue
                flow(f"flow.{side}", steps)
                if isinstance(steps, list) and breadth(steps) > MAX_FLOW_BREADTH:
                    problems.append(f"flow.{side}: {breadth(steps)} paths side by side is too wide to draw "
                                    f"(at most {MAX_FLOW_BREADTH}): show the part that changed, or merge outcomes")

    for i, screen in enumerate(record.get("screens") or []):
        if need(f"screens[{i}]", screen, "label", "after"):
            marked(f"screens[{i}]", screen)
            for side in ("before", "after"):
                if screen.get(side) and not (folder / screen[side]).is_file():
                    problems.append(f"screens[{i}].{side}: no file {screen[side]} in {folder}")
    for i, message in enumerate(record.get("messages") or []):
        if need(f"messages[{i}]", message, "label", "text"):
            marked(f"messages[{i}]", message)

    database = record.get("database")
    if database is not None and need("database", database, "counts", "tables"):
        for i, table in enumerate(database["tables"]):
            if not need(f"database.tables[{i}]", table, "name", "state", "columns"):
                continue
            one_of(f"database.tables[{i}].state", table["state"], TABLE_STATES, optional=False)
            for j, column in enumerate(table["columns"]):
                here = f"database.tables[{i}].columns[{j}]"
                if need(here, column, "name", "type", "state"):
                    one_of(f"{here}.state", column["state"], COLUMN_STATES, optional=False)
                    if column["state"] == "new" and not column.get("holds"):
                        problems.append(f"{here}: a new column says what it holds")
    if problems:
        raise RecordError("record.json cannot be drawn:\n- " + "\n- ".join(problems))


def breadth(steps: object) -> int:
    """How many paths a flow draws side by side at its widest."""
    widest = 1
    for item in steps if isinstance(steps, list) else []:
        branches = item.get("branches") if isinstance(item, dict) else None
        if isinstance(branches, list) and branches:
            widest = max(widest, sum(breadth(b.get("steps")) if isinstance(b, dict) else 1 for b in branches))
    return widest


# --------------------------------------------------------------------------- words


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def inline(text: object, fresh: bool = False) -> str:
    """Escaped text with the three marks a record may use: `code`, [a link](https://...) and ==changed words==."""
    out = esc(text)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', out)
    return re.sub(r"==(.+?)==", r'<mark class="chg-t">\1</mark>' if fresh else r"\1", out)


def pretty_date(iso: str) -> str:
    day = date.fromisoformat(str(iso))
    return f"{day.strftime('%b')} {day.day}, {day.year}"


def data_uri(path: Path) -> str:
    kind = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(
        path.suffix.lower(), "image/png")
    return f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"


# --------------------------------------------------------------------------- the page


class Page:
    def __init__(self, record: dict, folder: Path):
        self.record, self.folder = record, folder
        self.latest = len(record["versions"])
        self.sections = 0

    def fresh(self, item: dict) -> bool:
        """This version added or changed it. The first version marks nothing: everything in it is new."""
        return self.latest > 1 and item.get("since") == self.latest

    def tag(self, item: dict) -> str:
        return f' <span class="tag">{esc(item["mark"])}</span>' if self.fresh(item) else ""

    def heading(self, title: str) -> str:
        self.sections += 1
        return f'<h2><span class="num">{self.sections:02d}</span>{esc(title)}</h2>'

    # ----- header

    def header(self) -> str:
        record, version = self.record, self.record["versions"][-1]
        prs = []
        for pr in record["prs"]:
            name = REPO_NAMES.get(pr["repo"], pr["repo"])
            prs.append(f'<span class="pr"><a href="{esc(pr["url"])}">{esc(name)} #{esc(pr["number"])}</a> '
                       f'<span class="state state-{esc(pr["state"])}">{esc(pr["state"])}</span> '
                       f'<code>{esc(str(pr["head"])[:9])}</code></span>')
        ticket = record.get("ticket") or {}
        facts = [("Pull requests" if len(prs) > 1 else "Pull request", "".join(prs))]
        if ticket.get("key"):
            link = f'<a href="{esc(ticket["url"])}">{esc(ticket["key"])}</a>' if ticket.get("url") else esc(ticket["key"])
            facts.append(("Ticket", link))
        facts.append(("This version", f'<span><b>v{self.latest}</b> · {esc(pretty_date(version["date"]))}</span>'
                                      f'<span class="trigger">{inline(version["trigger"])}</span>'))
        rows = "".join(f'<div class="fact"><dt>{esc(k)}</dt><dd>{v}</dd></div>' for k, v in facts)
        return (f'<header class="top"><p class="eyebrow"><span>Impact record</span><span>{esc(record["key"])}</span>'
                f'<span>v{self.latest}</span></p><h1>{inline(record["title"])}</h1>'
                f'<p class="lede">{inline(record["summary"])}</p><dl class="facts">{rows}</dl></header>')

    def diffs(self, version: dict) -> str:
        items = "".join(f'<li><b class="k k-{esc(d["kind"].lower())}">{esc(d["kind"])}</b><span>{inline(d["text"])}</span></li>'
                        for d in version.get("changes") or [])
        return f'<ul class="difflist">{items}</ul>'

    def since(self) -> str:
        if self.latest < 2:
            return ""
        version = self.record["versions"][-1]
        return (f'<section class="since" aria-label="Since version {self.latest - 1}"><h2>Since v{self.latest - 1}'
                f'<span class="why">{inline(version["trigger"])}</span></h2>{self.diffs(version)}'
                '<p class="legend"><span class="swatch"></span>This colour marks what this version added or changed, '
                "here and further down the page.</p></section>")

    # ----- what changes

    def changes(self) -> str:
        record = self.record
        groups: dict[str, list[dict]] = {}
        for change in record["changes"]:
            groups.setdefault(change["who"], []).append(change)
        who = ""
        for name, items in groups.items():
            rows = "".join(f'<li class="{"chg" if self.fresh(c) else ""}">{inline(c["text"], self.fresh(c))}{self.tag(c)}</li>'
                           for c in items)
            who += f'<div class="who"><h3>{esc(name)}</h3><ul>{rows}</ul></div>'
        terms = ""
        for label, key in (("Defaults", "defaults"), ("Left out", "left_out"), ("Net new", "net_new"),
                           ("Data changes", "data_changes"), ("Shipping", "shipping")):
            value = record.get(key)
            if not value:
                continue
            body = ("<ul>" + "".join(f"<li>{inline(v)}</li>" for v in value) + "</ul>" if isinstance(value, list)
                    else inline(value))
            terms += f'<div class="term"><dt>{label}</dt><dd>{body}</dd></div>'
        return (f'<section class="block" id="changes">{self.heading("What changes")}<div class="who-groups">{who}</div>'
                f'<dl class="terms">{terms}</dl></section>')

    # ----- how it works

    def steps(self, items: list[dict]) -> str:
        out = []
        for i, item in enumerate(items):
            if i:
                out.append('<div class="arrow"></div>')
            state = item.get("state")
            tag = f'<span class="tag">{esc(state)}</span>' if state else ""
            note = f'<small>{inline(item["note"])}</small>' if item.get("note") else ""
            out.append(f'<div class="node node-{esc(item["kind"])}{" st-" + esc(state) if state else ""}">'
                       f'{tag}<span class="ntext">{inline(item["text"])}</span>{note}</div>')
            if item["kind"] == "check":
                branches = "".join(f'<div class="branch"><span class="blabel">{esc(b["label"])}</span>'
                                   f'{self.steps(b["steps"])}</div>' for b in item["branches"])
                out.append(f'<div class="stem"></div><div class="branches">{branches}</div>')
        return "".join(out)

    def flow(self) -> str:
        flow = self.record.get("flow")
        if not flow:
            return ""
        cols = ""
        if flow.get("before"):
            cols += f'<div class="flowcol"><p class="flowcap">Before</p><div class="flow">{self.steps(flow["before"])}</div></div>'
        cap = '<p class="flowcap">After</p>' if flow.get("before") else ""
        cols += f'<div class="flowcol">{cap}<div class="flow">{self.steps(flow["after"])}</div></div>'
        states = {s for s in self._states(flow["after"]) | self._states(flow.get("before") or [])}
        key = "".join(f'<span class="keyitem"><span class="node st-{s} mini"></span>{label}</span>'
                      for s, label in (("new", "new step"), ("changed", "changed step"), ("removed", "step removed"))
                      if s in states)
        return (f'<section class="block" id="flow">{self.heading("How it works")}'
                f'<figure class="flowfig"><div class="flows{" two" if flow.get("before") else ""}">{cols}</div>'
                f'<figcaption>{inline(flow["caption"])}{f"<span class=flowkey>{key}</span>" if key else ""}</figcaption>'
                "</figure></section>")

    def _states(self, items: list[dict]) -> set[str]:
        found: set[str] = set()
        for item in items:
            if item.get("state"):
                found.add(item["state"])
            for branch in item.get("branches") or []:
                found |= self._states(branch["steps"])
        return found

    # ----- what it looks like

    def screens(self) -> str:
        screens, messages = self.record.get("screens") or [], self.record.get("messages") or []
        if not screens and not messages:
            return ""
        out = ""
        for screen in screens:
            shots = ""
            for side in ("before", "after"):
                if screen.get(side):
                    cap = f'<span class="cap">{side.title()}</span>' if screen.get("before") else ""
                    shots += (f'<div class="shot shot-{side}">{cap}<img alt="{esc(screen["label"])}, {side}" '
                              f'src="{data_uri(self.folder / screen[side])}"></div>')
            note = f'<p class="shotnote">{inline(screen["note"])}</p>' if screen.get("note") else ""
            out += (f'<figure class="screen{" chg" if self.fresh(screen) else ""}"><figcaption><b>{inline(screen["label"])}</b>'
                    f'<span class="eg">example data</span>{self.tag(screen)}</figcaption>'
                    f'<div class="pair{" one" if not screen.get("before") else ""}">{shots}</div>{note}</figure>')
        for message in messages:
            out += (f'<figure class="message{" chg" if self.fresh(message) else ""}"><figcaption><b>{inline(message["label"])}</b>'
                    f'{self.tag(message)}</figcaption><blockquote>{inline(message["text"], self.fresh(message))}</blockquote></figure>')
        return f'<section class="block" id="screens">{self.heading("What it looks like")}<div class="figures">{out}</div></section>'

    # ----- the database

    def database(self) -> str:
        database = self.record.get("database")
        if not database:
            return (f'<section class="block" id="database">{self.heading("The database")}'
                    '<p class="quiet">No database changes.</p></section>')
        order = {"new": 0, "existing": 1, "dropped": 2}
        cards = ""
        for table in sorted(database["tables"], key=lambda t: order[t["state"]]):
            label = {"new": "new table", "existing": "existing table", "dropped": "table removed"}[table["state"]]
            cols = ""
            for column in table["columns"]:
                sign = {"new": "+ ", "removed": "− ", "existing": ""}[column["state"]]
                bits = [f'<span class="ctype">{esc(column["type"])}</span>']
                if "required" in column:
                    bits.append(f'<span class="creq">{"required" if column["required"] else "optional"}</span>')
                if column.get("default") not in (None, ""):
                    bits.append(f'<span class="cdef">default {esc(column["default"])}</span>')
                if column.get("points_at"):
                    bits.append(f'<span class="cref">→ {esc(column["points_at"])}</span>')
                holds = f'<p class="cholds">{inline(column["holds"])}</p>' if column.get("holds") else ""
                cols += (f'<div class="col st-{esc(column["state"])}"><code class="cname">{sign}{esc(column["name"])}</code>'
                         f'{"".join(bits)}{holds}</div>')
            other = table.get("other_columns")
            others = f'<p class="others">{int(other)} other existing columns</p>' if other else ""
            cards += (f'<div class="tablecard st-{esc(table["state"])}"><header><code>{esc(table["name"])}</code>'
                      f'<span class="tag">{label}</span></header><div class="cols">{cols}</div>{others}</div>')
        links = "".join(f"<li><code>{esc(link)}</code></li>" for link in database.get("links") or [])
        links = f'<div class="links"><h3>New links between tables</h3><ul>{links}</ul></div>' if links else ""
        also = f'<p class="quiet">{inline(database["also"])}</p>' if database.get("also") else ""
        revision = f' <code>{esc(database["revision"])}</code>' if database.get("revision") else ""
        return (f'<section class="block" id="database">{self.heading("The database")}'
                f'<p class="dbcounts">{inline(database["counts"])}{revision}</p><div class="tables">{cards}</div>{links}{also}</section>')

    def not_shown(self) -> str:
        items = self.record.get("not_shown") or []
        if not items:
            return ""
        rows = "".join(f"<li>{inline(item)}</li>" for item in items)
        return f'<section class="block" id="notshown">{self.heading("Not shown")}<ul class="plain">{rows}</ul></section>'

    # ----- history

    def history(self) -> str:
        rows = ""
        for version in reversed(self.record["versions"]):
            heads = "".join(f'<code>{esc(REPO_NAMES.get(repo, repo))} {esc(str(sha)[:9])}</code>'
                            for repo, sha in (version.get("heads") or {}).items())
            body = (self.diffs(version) if version.get("changes")
                    else '<p class="quiet">First version: everything on this page.</p>')
            current = " current" if version["n"] == self.latest else ""
            # An earlier version's PDF is linked once it has been posted; this version's is the file being read.
            pdf = (f'<a class="vpdf" href="{esc(version["pdf"])}">PDF</a>'
                   if str(version.get("pdf") or "").startswith("https://") and not current else "")
            rows += (f'<li class="ver{current}"><div class="vhead"><b>v{version["n"]}</b>'
                     f'<time datetime="{esc(version["date"])}">{esc(pretty_date(version["date"]))}</time>{pdf}'
                     f'<span class="vtrig">{inline(version["trigger"])}</span><span class="heads">{heads}</span></div>{body}</li>')
        return (f'<section class="block" id="history">{self.heading("Version history")}'
                f'<ol class="versions">{rows}</ol></section>')

    def html(self, template: str, *, for_print: bool = False) -> str:
        css = (TEMPLATES / "base.css").read_text() + "\n" + (TEMPLATES / f"{template}.css").read_text()
        record = self.record
        body = (self.header() + self.since() + self.changes() + self.flow() + self.screens() + self.database()
                + self.not_shown() + self.history())
        prs = ", ".join(f'{REPO_NAMES.get(p["repo"], p["repo"])} #{p["number"]}' for p in record["prs"])
        extra = PRINT_HEAD.replace("WIDTH", str(PAGE_WIDTH)).replace("MAXH", str(MAX_PAGE_HEIGHT)) if for_print else ""
        theme = ' data-theme="dark"' if for_print else ""
        return ("<!DOCTYPE html>\n"
                f'<html lang="en" data-template="{esc(template)}"{theme}>\n<head>\n<meta charset="utf-8">\n'
                '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                f'<title>{esc(record["key"])} impact</title>\n'
                f'<meta name="claude:search" content="Impact record for {esc(record["key"])} ({esc(prs)}): what the change '
                'delivers for carriers, reps and admins, how it works, screenshots, database changes and every version.">\n'
                f"<style>\n{css}\n</style>\n{extra}</head>\n<body>\n<main class=\"impact\">{body}"
                f'<footer class="foot">Impact record {esc(record["key"])} · v{self.latest} · screenshots use example data</footer>'
                "</main>\n</body>\n</html>\n")


# One tall PDF page, as wide as the page is drawn and exactly as long as it is; a record too long for one
# PDF page falls back to fixed pages, where base.css keeps cards, figures and rows from being cut in two.
PRINT_HEAD = """<style>html,body{-webkit-print-color-adjust:exact;print-color-adjust:exact}</style>
<script>
addEventListener("load", () => {
  const height = Math.ceil(document.documentElement.scrollHeight) + 1;
  const page = height <= MAXH ? `WIDTHpx ${height}px` : `WIDTHpx ${Math.round(WIDTH * 1.414)}px`;
  const style = document.createElement("style");
  style.textContent = `@page { size: ${page}; margin: 0 }`;
  document.head.appendChild(style);
});
</script>
"""


def find_chrome() -> str | None:
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return shutil.which("google-chrome") or shutil.which("chromium")


def write_pdf(page_html: str, out: Path, run=subprocess.run) -> None:
    chrome = find_chrome()
    if not chrome:
        raise RecordError("no Chrome, Chromium or Edge found to print the PDF with (pass --no-pdf for the page alone)")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "impact.html"
        source.write_text(page_html)
        run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-pdf-header-footer",
             f"--window-size={PAGE_WIDTH},1600", "--virtual-time-budget=5000", f"--user-data-dir={tmp}/profile",
             f"--print-to-pdf={out}", source.as_uri()], check=True, capture_output=True, timeout=180)
    if not out.is_file() or not out.stat().st_size:
        raise RecordError(f"Chrome wrote no PDF to {out}")


def render(folder: Path, *, template: str = TEMPLATE, pdf: bool = True) -> dict[str, Path]:
    source = folder / "record.json"
    try:
        record = json.loads(source.read_text())
    except OSError as error:
        raise RecordError(f"no record at {source}: {error}") from None
    except ValueError as error:
        raise RecordError(f"{source} is not valid JSON: {error}") from None
    check(record, folder)
    page = Page(record, folder)
    written = {"page": folder / "impact.html"}
    written["page"].write_text(page.html(template))
    snapshot = folder / "versions" / f"v{page.latest}.json"
    snapshot.parent.mkdir(exist_ok=True)
    snapshot.write_text(json.dumps(record, indent=2) + "\n")
    written["snapshot"] = snapshot
    if pdf:
        written["pdf"] = folder / f'{re.sub(r"[^A-Za-z0-9._-]+", "-", record["key"])}-impact-v{page.latest}.pdf'
        write_pdf(Page(record, folder).html(template, for_print=True), written["pdf"])
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draw an impact record: the page and its dark PDF.")
    parser.add_argument("folder", type=Path, help="the record's folder (holds record.json and its screenshots)")
    parser.add_argument("--no-pdf", action="store_true", help="write the page only")
    parser.add_argument("--template", default=TEMPLATE, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        written = render(args.folder.expanduser(), template=args.template, pdf=not args.no_pdf)
    except RecordError as error:
        print(error, file=sys.stderr)
        return 2
    for name, path in written.items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
