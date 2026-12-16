import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import lists  # noqa: E402
import sort  # noqa: E402


def entry(repo, badge=True):
    star = f"![⭐](https://img.shields.io/github/stars/{repo}?label=%E2%AD%90) " if badge else ""
    return f"- {star}[{repo}](https://github.com/{repo}) - d"


COUNTS = {"gh:o/a": 1, "gh:o/b": 5, "gh:o/c": 3}


class SortTest(unittest.TestCase):
    def lines(self, *es, section="APIs"):
        return ["# T", "", f"## {section}", ""] + list(es) + [""]

    def test_orders_by_stars(self):
        src = self.lines(entry("o/a"), entry("o/b"), entry("o/c"), "- [site](https://example.org) - d")
        new, _, failed = sort.sort_lines(src, COUNTS.get)
        names = [l.split("[")[2].split("]")[0] if "![⭐]" in l else "site"
                 for l in new if l.startswith("- ")]
        self.assertEqual(names, ["o/b", "o/c", "o/a", "site"])
        self.assertEqual(failed, [])

    def test_idempotent(self):
        src = self.lines(entry("o/a", badge=False), entry("o/b"), entry("o/c"))
        once, n, _ = sort.sort_lines(src, COUNTS.get)
        twice, n2, _ = sort.sort_lines(once, COUNTS.get)
        self.assertEqual((once, n2), (twice, 0))
        self.assertEqual(n, 1)

    def test_keeps_paragraphs(self):
        src = ["# T", "", "## Catholic-adjacent", "", "First paragraph.", "", "Second paragraph.", ""]
        new, _, _ = sort.sort_lines(src, COUNTS.get)
        self.assertEqual(new[2:], ["## Catholic-adjacent", "", "First paragraph.", "",
                                   "Second paragraph.", "", ""][0:7])
        self.assertIn("", new[new.index("First paragraph.") + 1:new.index("Second paragraph.")])

    def test_failure_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            for n in lists.LIST_FILES:
                body = self.lines(entry("o/a"), entry("o/b"))
                if n == lists.ATTIC_FILE:
                    body = self.lines(entry("o/fail"), section="Attic")
                (Path(d) / n).write_text("\n".join(body), encoding="utf-8")
            before = {n: (Path(d) / n).read_bytes() for n in lists.LIST_FILES}
            fake = lambda host, owner, repo: None if repo == "fail" else COUNTS.get(f"{host}:{owner}/{repo}", 0)  # noqa: E731
            with mock.patch.object(sort, "stars", fake), \
                    mock.patch.object(sys, "argv", ["sort.py", "--root", d]):
                with self.assertRaises(SystemExit) as cm:
                    sort.main()
            self.assertIn("lookup failed", str(cm.exception))
            after = {n: (Path(d) / n).read_bytes() for n in lists.LIST_FILES}
            self.assertEqual(before, after)

    def test_url_with_parentheses(self):
        src = self.lines("- [a](https://example.org/a_(b)) - d")
        new, _, _ = sort.sort_lines(src, COUNTS.get)
        self.assertEqual(new, src)

    def test_sorts_unknown_sections(self):
        src = self.lines(entry("o/a"), entry("o/b"), section="Games")
        new, _, _ = sort.sort_lines(src, COUNTS.get)
        self.assertEqual([x for x in new if x.startswith("- ")], [entry("o/b"), entry("o/a")])

    def test_keeps_text_after_an_entry(self):
        src = self.lines(entry("o/a"), "", "  A second paragraph.", "", entry("o/b"))
        new, _, _ = sort.sort_lines(src, COUNTS.get)
        self.assertEqual([x for x in new[3:] if x],
                         [entry("o/b"), entry("o/a"), "  A second paragraph."])

    def test_main_sorts_and_badges_every_file(self):
        api = {"https://api.github.com/repos/o/a": {"stargazers_count": 1, "stars_count": 99},
               "https://codeberg.org/api/v1/repos/o/b": {"stars_count": 5}}
        berg = "- [o/b](https://codeberg.org/o/b) - d"
        with tempfile.TemporaryDirectory() as d:
            for n in lists.LIST_FILES:
                (Path(d) / n).write_text("\n".join(self.lines(entry("o/a", badge=False), berg)))
            with mock.patch.object(sort, "api_get", api.__getitem__), \
                    mock.patch.object(sort, "_stars", {}), \
                    mock.patch.object(sys, "argv", ["sort.py", "--root", d]), \
                    contextlib.redirect_stdout(io.StringIO()):
                sort.main()
            for n in lists.LIST_FILES:
                got = [x for x in (Path(d) / n).read_text().split("\n") if x.startswith("- ")]
                self.assertIn("[o/b]", got[0], n)
                self.assertEqual(got[1], entry("o/a"), n)


if __name__ == "__main__":
    unittest.main()
