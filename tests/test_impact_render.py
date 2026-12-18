import base64
import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills/impact/render.py"

spec = importlib.util.spec_from_file_location("impact_render", SCRIPT)
render = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render)

# The smallest PNG there is: one transparent pixel.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")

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
    "flow": {"caption": "A held offer is checked against the load before every reminder.",
             "after": [
                 {"kind": "start", "text": "A reminder comes due"},
                 {"kind": "check", "text": "Does the load have a carrier?", "state": "new", "branches": [
                     {"label": "No", "steps": [{"kind": "outcome", "text": "The reminder goes out"}]},
                     {"label": "Yes", "steps": [{"kind": "outcome", "text": "Nothing is sent", "state": "new"}]}]}]},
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
        return render.Page(record, self.folder).html(render.TEMPLATE, **kwargs)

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
                     "Does the load have a carrier?", "Load Details › Offers", "example data", "Still with the team on load 5001.",
                     "1 new column", "+ held_at", "30 other existing columns", "offer.load_id → loads.id", "Review round 1 (Steve)",
                     "Pull request opened"):
            self.assertIn(text, page)
        self.assertEqual(page.count("data:image/png;base64,"), 2)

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
        for sheet in render.TEMPLATES.glob("*.css"):
            self.assertNotIn("@media (max-width", sheet.read_text(), sheet.name)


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

    def test_a_flow_too_wide_for_the_page_is_refused(self):
        def wide(record):
            leaf = [{"kind": "outcome", "text": "x"}]
            pair = lambda: [{"kind": "check", "text": "q?", "branches": [{"label": "a", "steps": leaf}, {"label": "b", "steps": leaf}]}]
            record["flow"]["after"] = [{"kind": "check", "text": "q?", "branches": [
                {"label": "a", "steps": pair()}, {"label": "b", "steps": pair()}, {"label": "c", "steps": leaf}]}]
        self.assertIn("5 paths side by side is too wide", self.problems(wide))

    def test_a_check_needs_branches_and_only_a_check_has_them(self):
        self.assertIn("a check has two or more branches", self.problems(lambda r: r["flow"]["after"][1].pop("branches")))
        self.assertIn("only a check has branches",
                      self.problems(lambda r: r["flow"]["after"][0].update(branches=[{"label": "a", "steps": []}])))

    def test_a_new_column_says_what_it_holds(self):
        self.assertIn("a new column says what it holds",
                      self.problems(lambda r: r["database"]["tables"][0]["columns"][1].pop("holds")))


class Files(Folder):
    def test_render_writes_the_page_and_keeps_the_version(self):
        self.write(RECORD)
        written = render.render(self.folder, pdf=False)
        self.assertEqual(set(written), {"page", "snapshot"})
        self.assertIn("Held offers stop reminding", written["page"].read_text())
        self.assertEqual(json.loads((self.folder / "versions/v2.json").read_text())["versions"][-1]["n"], 2)

    def test_the_pdf_is_named_for_the_record_and_its_version(self):
        self.write(RECORD)
        seen = {}

        def fake_pdf(page_html, out):
            seen["dark"] = 'data-theme="dark"' in page_html
            out.write_bytes(b"%PDF")

        original, render.write_pdf = render.write_pdf, fake_pdf
        self.addCleanup(setattr, render, "write_pdf", original)
        written = render.render(self.folder)
        self.assertEqual(written["pdf"].name, "ENG-1-impact-v2.pdf")
        self.assertTrue(seen["dark"])

    def test_chrome_is_asked_for_one_page_without_browser_headers(self):
        calls = []

        def run(cmd, **kwargs):
            calls.append(cmd)
            Path(next(a for a in cmd if a.startswith("--print-to-pdf=")).split("=", 1)[1]).write_bytes(b"%PDF")

        original, render.find_chrome = render.find_chrome, lambda: "/chrome"
        self.addCleanup(setattr, render, "find_chrome", original)
        render.write_pdf("<html></html>", self.folder / "out.pdf", run=run)
        self.assertIn("--no-pdf-header-footer", calls[0])
        self.assertIn(f"--window-size={render.PAGE_WIDTH},1600", calls[0])

    def test_a_bad_record_exits_2_with_the_reasons(self):
        self.write({"key": "ENG-1"})
        self.assertEqual(render.main([str(self.folder), "--no-pdf"]), 2)
        self.assertFalse((self.folder / "impact.html").exists())


if __name__ == "__main__":
    unittest.main()
