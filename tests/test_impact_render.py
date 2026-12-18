import base64
import copy
import hashlib
import importlib.util
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills/impact/render.py"

spec = importlib.util.spec_from_file_location("impact_render", SCRIPT)
render = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render)

# The smallest PNG there is: one transparent pixel.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")

FLOW = """flowchart TD
  due("A reminder comes due") --> covered{"Does the load have a carrier?"}:::new
  covered -->|No| sent("The reminder goes out")
  covered -->|Yes| quiet("Nothing is sent"):::new
"""

RECORD = {
    "key": "ENG-1",
    "title": "Held offers stop reminding once the load is covered",
    "summary": "A held offer on a load the team already covered no longer reminds anyone.",
    "ticket": {"key": "ENG-1", "url": "https://linear.app/envoyai/issue/ENG-1"},
    "prs": [{"repo": "envoyai-backend", "number": 3455, "url": "https://github.com/envoy-ai/envoyai-backend/pull/3455",
             "state": "open", "head": "abcdef0123456789"}],
    "changes": [
        {"who": "Reps", "text": "No reminder about a held offer once the load has a carrier."},
        {"who": "Reps", "text": "The offer closes ==after 15 minutes== with <no> word to them.", "since": 2, "mark": "changed"},
        {"who": "Carriers", "text": "No \"still with the team\" email on a covered load."},
    ],
    "defaults": "On for every organization.",
    "data_changes": ["`offer.held_at`: when the offer was held."],
    "shipping": "Open. Nothing has to deploy first.",
    "flow": {"caption": "A held offer is checked against the load before every reminder.", "after": FLOW},
    "screens": [{"label": "Load Details › Offers", "before": "shots/1-before.png", "after": "shots/1-after.png"}],
    "messages": [{"label": "The carrier's email", "text": "Still with the team on load 5001."}],
    "database": {"counts": "1 new column", "revision": "20261216_x", "tables": [
        {"name": "offer", "state": "existing", "other_columns": 30, "columns": [
            {"name": "id", "type": "uuid", "state": "existing"},
            {"name": "held_at", "type": "timestamptz", "required": False, "state": "new", "holds": "When it was held."}]}],
        "links": ["offer.load_id → loads.id"], "also": "also: 1 index"},
    "not_shown": ["The reminder email: unchanged."],
    "versions": [
        {"n": 1, "date": "2026-12-16", "trigger": "Pull request opened", "heads": {"envoyai-backend": "1111111111111"},
         "pdf": "https://uploads.linear.app/v1.pdf"},
        {"n": 2, "date": "2026-12-17", "trigger": "Review round 1 (Steve)", "heads": {"envoyai-backend": "abcdef0123456789"},
         "changes": [{"kind": "Changed", "text": "The offer closes after 15 minutes, not at once."},
                     {"kind": "Dropped", "text": "A setting for the wait: decided against."}]},
    ],
}


def drawn(flows):
    """Stands in for Mermaid: one marked picture per flow and palette."""
    return {f"{side}-{theme}": f'<svg data-flow="{side}-{theme}"></svg>' for side in flows for theme in render.THEMES}


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "shots").mkdir()
        for name in ("1-before.png", "1-after.png"):
            (self.folder / "shots" / name).write_bytes(PNG)

    def write(self, record):
        (self.folder / "record.json").write_text(json.dumps(record))

    def page(self, record=RECORD, **kwargs):
        render.check(record, self.folder)
        flow = record.get("flow") or {}
        flows = drawn({side: flow[side] for side in render.FLOW_SIDES if flow.get(side)})
        return render.Page(record, self.folder, flows).html(**kwargs)

    def problems(self, change):
        record = copy.deepcopy(RECORD)
        change(record)
        with self.assertRaises(render.RecordError) as raised:
            render.check(record, self.folder)
        return str(raised.exception)


class Page(Folder):
    def test_every_part_of_the_record_is_on_the_page_in_order(self):
        page = self.page()
        order = [page.index(f'id="{name}"') for name in ("changes", "flow", "screens", "database", "notshown", "history")]
        self.assertEqual(order, sorted(order))
        for text in ("Held offers stop reminding", "envoyai-backend/pull/3455", "abcdef012", "ENG-1", "On for every organization.",
                     "A held offer is checked against the load", "Load Details › Offers", "example data",
                     "Still with the team on load 5001.", "1 new column", "+ held_at", "30 other existing columns",
                     "offer.load_id → loads.id", "Review round 1 (Steve)", "Pull request opened"):
            self.assertIn(text, page)
        self.assertEqual(page.count("data:image/png;base64,"), 2)
        self.assertNotIn("<script", page)  # the page a person opens runs nothing

    def test_only_what_the_newest_version_touched_is_marked(self):
        page = self.page()
        self.assertEqual(page.count('<li class="chg">'), 1)
        self.assertIn('<mark class="chg-t">after 15 minutes</mark>', page)
        self.assertIn("Since v1", page)
        older = copy.deepcopy(RECORD)
        older["versions"].append({"n": 3, "date": "2026-12-18", "trigger": "Fix", "changes": [{"kind": "Added", "text": "x"}]})
        later = self.page(older)
        self.assertNotIn('<li class="chg">', later)  # version 2's marks are history once version 3 exists
        self.assertNotIn("chg-t", later.split("</style>", 1)[1])
        self.assertIn("after 15 minutes", later)

    def test_a_first_version_marks_nothing_and_has_no_since_box(self):
        first = copy.deepcopy(RECORD)
        first["versions"] = first["versions"][:1]
        first["changes"][1] = {"who": "Reps", "text": "The offer closes after 15 minutes."}
        page = self.page(first)
        self.assertNotIn('class="since"', page)
        self.assertNotIn('<li class="chg">', page)
        self.assertIn("First version", page)

    def test_the_history_lists_every_version_newest_first_and_links_earlier_pdfs(self):
        history = self.page().split('id="history"', 1)[1]
        self.assertLess(history.index("<b>v2</b>"), history.index("<b>v1</b>"))
        self.assertIn('href="https://uploads.linear.app/v1.pdf"', history)
        self.assertIn("A setting for the wait: decided against.", history)

    def test_words_are_escaped_and_only_the_three_marks_are_read(self):
        page = self.page()
        self.assertIn("&lt;no&gt; word", page)
        self.assertIn("<code>offer.held_at</code>", page)
        self.assertEqual(render.inline("see [the ticket](https://linear.app/x) <b>"),
                         'see <a href="https://linear.app/x">the ticket</a> &lt;b&gt;')
        self.assertEqual(render.inline("[x](javascript:alert(1))"), "[x](javascript:alert(1))")

    def test_no_database_says_so_and_empty_parts_are_left_out(self):
        bare = {k: v for k, v in RECORD.items() if k not in ("database", "flow", "screens", "messages", "not_shown")}
        page = self.page(bare)
        self.assertIn("No database changes.", page)
        for name in ("flow", "screens", "notshown"):
            self.assertNotIn(f'id="{name}"', page)

    def test_the_pdf_page_is_dark_and_sized_to_the_page_whatever_the_viewer_uses(self):
        self.assertNotIn("data-theme", self.page().split("<head>", 1)[0])
        printed = self.page(for_print=True)
        self.assertIn('data-theme="dark"', printed.split("<head>", 1)[0])
        self.assertIn("@page { size:", printed)
        self.assertIn("print-color-adjust:exact", printed)

    def test_narrow_screen_rules_never_apply_to_the_pdf(self):
        """A printed page reports its paper's width: a bare max-width rule would fold the PDF into one column."""
        self.assertNotIn("@media (max-width", render.STYLE.read_text())


class Flowchart(Folder):
    def test_the_page_carries_both_drawings_and_the_pdf_only_the_dark_one(self):
        page, printed = self.page(), self.page(for_print=True)
        self.assertIn('data-flow="after-light"', page)
        self.assertIn('data-flow="after-dark"', page)
        self.assertNotIn('data-flow="after-light"', printed)
        self.assertIn('data-flow="after-dark"', printed)

    def test_before_and_after_are_labelled_only_when_both_are_shown(self):
        self.assertNotIn('class="flowcap"', self.page())
        both = copy.deepcopy(RECORD)
        both["flow"]["before"] = "flowchart TD\n  due(\"A reminder comes due\") --> sent(\"The reminder goes out\")\n"
        page = self.page(both)
        self.assertLess(page.index(">Before<"), page.index(">After<"))
        self.assertIn('data-flow="before-dark"', page)

    def test_the_key_names_only_the_marks_the_flow_uses(self):
        page = self.page()
        self.assertIn("new step", page)
        self.assertNotIn("changed step", page)
        self.assertNotIn("step removed", page)

    def test_a_flow_is_top_down_and_leaves_its_look_to_the_page(self):
        def flow(text):
            return lambda r: r["flow"].update(after=text)
        self.assertIn("starts with `flowchart TD`", self.problems(flow("flowchart LR\n  a --> b")))
        self.assertIn("no `classDef` line", self.problems(flow(FLOW + "  classDef new fill:#f00;\n")))
        self.assertIn("no `style` line", self.problems(flow(FLOW + "  style due fill:#f00\n")))
        self.assertIn("no `%%{init}%%` directive", self.problems(flow('%%{init: {"theme": "forest"}}%%\n' + FLOW)))
        self.assertIn("`done` is not a step mark", self.problems(flow(FLOW.replace(":::new", ":::done", 1))))
        self.assertIn("Mermaid text", self.problems(flow([{"kind": "step", "text": "x"}])))

    def test_the_flowchart_takes_its_colours_from_the_page(self):
        tones = render.palettes(render.STYLE.read_text())
        self.assertNotEqual(tones["light"]["bg"], tones["dark"]["bg"])
        self.assertEqual(tones["dark"]["font-body"], tones["light"]["font-body"])  # fonts are set once, for both
        source = render.flow_source(FLOW, tones["dark"])
        self.assertTrue(source.startswith(FLOW.rstrip()))
        self.assertIn(f"classDef new fill:{tones['dark']['accent-wash']},stroke:{tones['dark']['accent']}", source)
        self.assertIn("classDef removed", source)

    def chrome(self, answer):
        """draw_flows with Chrome and the library faked: returns what Chrome was asked and what came back."""
        seen = {}

        def run(cmd, **kwargs):
            seen["page"] = Path(cmd[-1].replace("file://", "")).read_text()
            body = base64.b64encode(json.dumps(answer).encode()).decode()
            return types.SimpleNamespace(stdout=f'<html><pre id="drawn">{body}</pre></html>')

        with mock.patch.object(render, "find_chrome", lambda: "/chrome"), \
                mock.patch.object(render, "mermaid_library", lambda: Path("/vendor/mermaid.min.js")):
            try:
                seen["out"] = render.draw_flows({"after": FLOW}, run=run)
            except render.RecordError as error:
                seen["error"] = str(error)
        return seen

    def test_each_flow_is_drawn_once_per_palette(self):
        seen = self.chrome({"after-light": {"svg": "<svg>l</svg>"}, "after-dark": {"svg": "<svg>d</svg>"}})
        self.assertEqual(seen["out"], {"after-light": "<svg>l</svg>", "after-dark": "<svg>d</svg>"})
        self.assertIn('src="file:///vendor/mermaid.min.js"', seen["page"])
        jobs = json.loads(seen["page"].split("const jobs = ", 1)[1].split(";\n", 1)[0].replace("<\\/", "</"))
        self.assertEqual(set(jobs), {"light", "dark"})
        self.assertIn("classDef new", jobs["dark"]["flows"]["after-dark"])
        self.assertNotEqual(jobs["light"]["config"]["themeVariables"], jobs["dark"]["config"]["themeVariables"])

    def test_text_mermaid_cannot_read_is_refused_with_its_reason(self):
        seen = self.chrome({"after-light": {"error": "Parse error on line 3:\n  a -->"}, "after-dark": {"error": "x"}})
        self.assertIn("flow.after is not a flowchart Mermaid can draw: Parse error on line 3: a -->", seen["error"])

    def test_the_library_is_the_pinned_file_or_nothing(self):
        good = b"mermaid build"
        with mock.patch.object(render, "VENDOR", self.folder / "vendor"), \
                mock.patch.object(render, "MERMAID_SHA256", hashlib.sha256(good).hexdigest()):
            with self.assertRaises(render.RecordError) as raised:
                render.mermaid_library(fetch=lambda url: b"something else")
            self.assertIn("not the file this script pinned", str(raised.exception))
            self.assertFalse((self.folder / "vendor").exists())
            path = render.mermaid_library(fetch=lambda url: good)
            self.assertEqual(path.read_bytes(), good)

            def offline(url):
                raise OSError("no network")
            self.assertEqual(render.mermaid_library(fetch=offline), path)  # kept: the next run needs no network
            path.write_bytes(b"tampered")
            with self.assertRaises(render.RecordError):
                render.mermaid_library(fetch=offline)

    @unittest.skipUnless(render.find_chrome() and (render.VENDOR / f"mermaid-{render.MERMAID_VERSION}.min.js").is_file(),
                         "needs Chrome and the downloaded Mermaid build")
    def test_real_mermaid_draws_the_flow_and_refuses_broken_text(self):
        out = render.draw_flows({"after": FLOW})
        self.assertEqual(set(out), {"after-light", "after-dark"})
        self.assertIn("Does the load have a carrier?", out["after-dark"])
        self.assertTrue(out["after-dark"].startswith("<svg"))
        with self.assertRaises(render.RecordError) as raised:
            render.draw_flows({"after": "flowchart TD\n  a -->"})
        self.assertIn("flow.after is not a flowchart Mermaid can draw", str(raised.exception))


class Refusals(Folder):
    def test_every_problem_is_listed_at_once(self):
        def broken(record):
            del record["summary"]
            record["prs"][0]["state"] = "ready"
            record["versions"][1]["n"] = 5
            record["changes"][0]["mark"] = "tweaked"
        said = self.problems(broken)
        for part in ("missing summary", "'ready' is not one of", "numbered 1, 2, 3", "'tweaked' is not one of"):
            self.assertIn(part, said)

    def test_a_later_version_says_what_changed(self):
        self.assertIn("says what changed", self.problems(lambda r: r["versions"][1].pop("changes")))

    def test_a_mark_names_the_version_that_made_it(self):
        self.assertIn("since and mark go together", self.problems(lambda r: r["changes"][0].update(mark="new")))
        self.assertIn("not a version of this record", self.problems(lambda r: r["changes"][1].update(since=7)))

    def test_a_screenshot_that_is_not_there_is_named(self):
        self.assertIn("no file shots/missing.png", self.problems(lambda r: r["screens"][0].update(after="shots/missing.png")))

    def test_a_new_column_says_what_it_holds(self):
        self.assertIn("a new column says what it holds",
                      self.problems(lambda r: r["database"]["tables"][0]["columns"][1].pop("holds")))


class Files(Folder):
    def test_render_writes_the_page_and_keeps_the_version(self):
        self.write(RECORD)
        asked = []
        written = render.render(self.folder, pdf=False, draw=lambda flows: asked.append(flows) or drawn(flows))
        self.assertEqual(set(written), {"page", "snapshot"})
        self.assertEqual(asked, [{"after": FLOW}])
        self.assertIn("Held offers stop reminding", written["page"].read_text())
        self.assertEqual(json.loads((self.folder / "versions/v2.json").read_text())["versions"][-1]["n"], 2)

    def test_a_record_with_no_flow_draws_none(self):
        self.write({k: v for k, v in RECORD.items() if k != "flow"})
        render.render(self.folder, pdf=False, draw=lambda flows: self.fail("nothing to draw"))

    def test_the_pdf_is_named_for_the_record_and_its_version(self):
        self.write(RECORD)
        seen = {}

        def fake_pdf(page_html, out):
            seen["dark"] = 'data-theme="dark"' in page_html
            out.write_bytes(b"%PDF")

        with mock.patch.object(render, "write_pdf", fake_pdf):
            written = render.render(self.folder, draw=drawn)
        self.assertEqual(written["pdf"].name, "ENG-1-impact-v2.pdf")
        self.assertTrue(seen["dark"])

    def test_chrome_is_asked_for_one_page_without_browser_headers(self):
        calls = []

        def run(cmd, **kwargs):
            calls.append(cmd)
            Path(next(a for a in cmd if a.startswith("--print-to-pdf=")).split("=", 1)[1]).write_bytes(b"%PDF")

        with mock.patch.object(render, "find_chrome", lambda: "/chrome"):
            render.write_pdf("<html></html>", self.folder / "out.pdf", run=run)
        self.assertIn("--no-pdf-header-footer", calls[0])
        self.assertIn(f"--window-size={render.PAGE_WIDTH},1600", calls[0])

    def test_a_bad_record_exits_2_with_the_reasons(self):
        self.write({"key": "ENG-1"})
        self.assertEqual(render.main([str(self.folder), "--no-pdf"]), 2)
        self.assertFalse((self.folder / "impact.html").exists())


if __name__ == "__main__":
    unittest.main()
