import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import lists  # noqa: E402

DOC = """# T

[x](EMERGING.md)

## Contents

- [APIs](#apis)
- [Data](#data)

## APIs

- [one](https://github.com/o/one) - First,
continued here.
- [site](https://example.org/a_(b)) - Site.

## Data

- [two](https://codeberg.org/o/two) - Second.
""".split("\n")


def at(lines, ident):
    """Index of the entry with this identifier."""
    return next(x.start for x in lists.entries(lines)
                if lists.primary(x.lines[0])[0] == ident)


class ListsTest(unittest.TestCase):
    def test_entries(self):
        es = lists.entries(DOC)
        self.assertEqual([e.section for e in es], ["APIs", "APIs", "Data"])
        self.assertEqual(len(es[0].lines), 2)

    def test_primary(self):
        ids = [lists.primary(e.lines[0])[0] for e in lists.entries(DOC)]
        self.assertEqual(ids, ["gh:o/one", "url:https://example.org/a_(b)", "cb:o/two"])

    def test_remove_takes_continuation_lines(self):
        new, got = lists.remove_entry(DOC, at(DOC, "gh:o/one"))
        self.assertEqual(len(got), 2)
        self.assertFalse(any("First," in l or "continued here" in l for l in new))

    def test_add_to_existing_section(self):
        new = lists.add_entry(DOC, "Data", ["- [n](https://github.com/o/n) - New."])
        es = [e for e in lists.entries(new) if e.section == "Data"]
        self.assertEqual(es[-1].lines[0], "- [n](https://github.com/o/n) - New.")

    def test_add_creates_section_in_order(self):
        new = lists.add_entry(DOC, "Web-Apps", ["- [w](https://github.com/o/w) - W."])
        heads = [l for l in new if l.startswith("## ")]
        self.assertEqual(heads, ["## Contents", "## APIs", "## Web-Apps", "## Data"])
        c = [l for l in new if l.startswith("- [") and "(#" in l]
        self.assertEqual(c, ["- [APIs](#apis)", "- [Web Apps](#web-apps)", "- [Data](#data)"])

    def test_add_creates_intro(self):
        new = lists.add_entry(DOC, "Catholic-adjacent", ["- [w](https://github.com/o/w) - W."])
        self.assertIn(lists.SECTION_INTROS["Catholic-adjacent"], new)
        self.assertIn("- [Catholic-adjacent](#catholic-adjacent)", new)

    def test_drop_empty_sections(self):
        doc = DOC + ["", "## Credits", "", "Thanks to everyone.", ""]
        doc = ["## What We Include", "", "Text.", ""] + doc
        new, _ = lists.remove_entry(doc, at(doc, "cb:o/two"))
        new = lists.drop_empty_sections(new)
        self.assertNotIn("## Data", new)
        self.assertNotIn("- [Data](#data)", new)
        self.assertIn("## Credits", new)
        self.assertIn("## What We Include", new)
        self.assertIn("## APIs", new)

    def test_load_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "README.md").write_text("x")
            with self.assertRaises(SystemExit) as cm:
                lists.load(Path(d))
            self.assertIn("EMERGING.md", str(cm.exception))

    def test_save_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            for n in lists.LIST_FILES:
                (Path(d) / n).write_text("\n".join(DOC), encoding="utf-8")
            before = {n: (Path(d) / n).read_bytes() for n in lists.LIST_FILES}
            lists.save(lists.load(Path(d)), Path(d))
            after = {n: (Path(d) / n).read_bytes() for n in lists.LIST_FILES}
            self.assertEqual(before, after)

    def test_failed_save_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            for n in lists.LIST_FILES:
                (Path(d) / n).write_text("old", encoding="utf-8")
            docs = {n: ["new"] for n in lists.LIST_FILES}
            docs[lists.ATTIC_FILE] = ["\ud800"]          # can't be written as UTF-8
            with self.assertRaises(UnicodeEncodeError):
                lists.save(docs, Path(d))
            self.assertEqual({p.name: p.read_text(encoding="utf-8") for p in Path(d).iterdir()},
                             {n: "old" for n in lists.LIST_FILES})

    def test_unknown_sections_hold_entries_but_notes_do_not(self):
        doc = DOC + ["## Games", "", "- [g](https://github.com/o/g) - G.", "",
                     "## Credits", "", "- [c](https://github.com/o/c) - C.", ""]
        self.assertEqual([e.section for e in lists.entries(doc)],
                         ["APIs", "APIs", "Data", "Games"])

    def test_entry_keeps_its_indented_paragraph(self):
        doc = ["## APIs", "", "- [a](https://github.com/o/a) - A.", "", "  More on A.", "",
               "- [b](https://github.com/o/b) - B.", ""]
        self.assertEqual([e.lines for e in lists.entries(doc)], [doc[2:5], doc[6:7]])

    def test_first_section_fills_an_empty_contents_list(self):
        new = lists.add_entry(["# T", "", "## Contents", ""], "Data",
                              ["- [w](https://github.com/o/w) - W."])
        self.assertEqual(new, ["# T", "", "## Contents", "", "- [Data](#data)", "", "## Data",
                               "", "- [w](https://github.com/o/w) - W.", ""])

    def test_contents_label_keeps_the_hyphen_of_faith_related(self):
        name = "Christian and Faith-Related"
        new = lists.add_entry(DOC, name, ["- [w](https://github.com/o/w) - W."])
        self.assertIn("- [Christian and Faith-Related](#christian-and-faith-related)", new)
        new, _ = lists.remove_entry(new, at(new, "gh:o/w"))
        self.assertFalse(any("Faith" in x for x in lists.drop_empty_sections(new)))

    def test_entry_keeps_tabbed_paragraph_and_hash_text(self):
        doc = ["## APIs", "", "- [a](https://github.com/o/a) - A,", "#1 in Italy.", "",
               "\tMore on A.", "", "### Sub", ""]
        self.assertEqual([x.lines for x in lists.entries(doc)], [doc[2:6]])

    def test_hand_added_sections_are_listed_and_dropped_like_others(self):
        doc = DOC[:8] + ["- [Credits](#credits)"] + DOC[8:] + ["## Credits", "", "Thanks.", ""]
        new = lists.add_entry(doc, "Board Games", ["- [g](https://github.com/o/g) - G."])
        new = lists.add_entry(new, "Comics", ["- [c](https://github.com/o/c) - C."])
        self.assertEqual([x for x in new if x.startswith("## ")],
                         ["## Contents", "## APIs", "## Data", "## Board Games", "## Comics",
                          "## Credits"])
        self.assertEqual([x for x in new if "](#" in x],
                         ["- [APIs](#apis)", "- [Data](#data)", "- [Board Games](#board-games)",
                          "- [Comics](#comics)", "- [Credits](#credits)"])
        for ident in ("gh:o/g", "gh:o/c"):
            new, _ = lists.remove_entry(new, at(new, ident))
        self.assertEqual(lists.drop_empty_sections(new), doc)

    def test_remove_entry_takes_the_copy_asked_for(self):
        doc = ["## APIs", "", "- [a](https://github.com/o/a) - API.", "",
               "## Data", "", "- [a](https://github.com/o/a) - Data.", ""]
        new, got = lists.remove_entry(doc, 6)
        self.assertEqual(got, [doc[6]])
        self.assertIn(doc[2], new)
        with self.assertRaises(KeyError):
            lists.remove_entry(doc, 3)

    def test_contents_line_of_hand_added_sections_matches_github(self):
        for name, line in (("Games!", "- [Games!](#games)"),
                           ("Q & A", "- [Q & A](#q--a)"),
                           ("Sci-Fi", "- [Sci-Fi](#sci-fi)"),
                           ("Città", "- [Città](#città)"),
                           ("Web-Apps", "- [Web Apps](#web-apps)")):
            new = lists.add_entry(DOC, name, ["- [w](https://github.com/o/w) - W."])
            self.assertIn(line, new)
            new = lists.remove_entry(new, new.index("- [w](https://github.com/o/w) - W."))[0]
            self.assertNotIn(line, lists.drop_empty_sections(new))


if __name__ == "__main__":
    unittest.main()
