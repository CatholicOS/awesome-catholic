import contextlib
import io
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import audit  # noqa: E402
import lists  # noqa: E402

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def months_ago(n):
    return NOW - timedelta(days=int(n * 30.44))


def e(repo, host="github.com", extra=""):
    return f"- [{repo}](https://{host}/{repo}) - d{extra}"


def doc(**sections):
    """doc(APIs=[...entries], Attic=[...]) -> lines"""
    out = ["# T", "", "## Contents", ""]
    for name, es in sections.items():
        name = {"Catholic_adjacent": "Catholic-adjacent",
                "Christian": "Christian and Faith-Related",
                "Web_Apps": "Web-Apps"}.get(name, name)
        out += [f"## {name}", ""] + "\n".join(es).split("\n") + [""]
    return out


def docs(readme=(), emerging=(), websites=(), attic=(), section="APIs"):
    def mk(es, sec=section):
        return doc(**{sec: list(es)}) if es else ["# T", ""]
    return {lists.README: mk(readme), lists.EMERGING: mk(emerging),
            lists.WEBSITES: mk(websites, "Websites"),
            lists.ATTIC_FILE: mk(attic, "Attic")}


def fake(table):
    calls = []

    def status(ident):
        calls.append(ident)
        return table.get(ident)
    status.calls = calls
    return status


S = audit.Status


class AuditTest(unittest.TestCase):
    def plan(self, d, table):
        return audit.plan_moves(d, fake(table), NOW)

    def test_promotes_at_three(self):
        d = docs(emerging=[e("o/a"), e("o/b")])
        p = self.plan(d, {"gh:o/a": S(3, months_ago(1), False),
                          "gh:o/b": S(2, months_ago(1), False)})
        self.assertEqual([(m.ident, m.dst, m.section) for m in p.moves],
                         [("gh:o/a", lists.README, "APIs")])

    def test_promotes_codeberg(self):
        d = docs(emerging=[e("o/a", "codeberg.org")])
        p = self.plan(d, {"cb:o/a": S(4, months_ago(1), False)})
        self.assertEqual(p.moves[0].dst, lists.README)

    def test_readme_never_demotes(self):
        d = docs(readme=[e("o/a")])
        self.assertEqual(self.plan(d, {"gh:o/a": S(0, months_ago(1), False)}).moves, [])

    def test_stale_beats_promotion(self):
        d = docs(emerging=[e("o/a")])
        p = self.plan(d, {"gh:o/a": S(5, months_ago(40), False)})
        self.assertEqual((p.moves[0].dst, p.moves[0].section), (lists.ATTIC_FILE, "APIs"))
        new = audit.apply_plan(d, p)
        self.assertIn("<!-- origin: APIs -->", "\n".join(new[lists.ATTIC_FILE]))

    def test_archived_goes_to_attic(self):
        d = docs(readme=[e("o/a")])
        p = self.plan(d, {"gh:o/a": S(9, months_ago(1), True)})
        self.assertEqual((p.moves[0].dst, p.moves[0].detail), (lists.ATTIC_FILE, "archived"))

    def test_kept_repo_does_not_age(self):
        d = docs(readme=[e("O/Kept"), e("o/b")], emerging=[e("o/c")])
        old = S(1, months_ago(40), False)
        with mock.patch.object(audit, "KEEP", {"gh:o/kept", "gh:o/c"}):
            p = self.plan(d, {"gh:o/kept": old, "gh:O/Kept": old, "gh:o/b": old,
                              "gh:o/c": S(3, months_ago(40), False)})
        self.assertEqual([(m.ident, m.dst) for m in p.moves],
                         [("gh:o/b", lists.ATTIC_FILE), ("gh:o/c", lists.README)])

    def test_kept_repo_still_moves_when_archived(self):
        d = docs(readme=[e("o/kept")])
        with mock.patch.object(audit, "KEEP", {"gh:o/kept"}):
            p = self.plan(d, {"gh:o/kept": S(9, months_ago(1), True)})
        self.assertEqual(p.moves[0].dst, lists.ATTIC_FILE)

    def test_keep_names_listed_repos(self):
        # A renamed or removed entry would silently lose its exception.
        listed = set()
        for f in (lists.README, lists.EMERGING, lists.ATTIC_FILE):
            lines = (lists.REPO_ROOT / f).read_text(encoding="utf-8").split("\n")
            listed |= {(lists.primary(x.lines[0])[0] or "").lower()
                       for x in lists.entries(lines)}
        self.assertLessEqual(audit.KEEP, listed)

    def test_excluded_sections_do_not_age(self):
        d = docs(readme=[e("o/a")], emerging=[e("o/b"), e("o/c")], section="Catholic-adjacent")
        p = self.plan(d, {"gh:o/a": S(9, months_ago(60), False),
                          "gh:o/b": S(9, months_ago(60), False),
                          "gh:o/c": S(1, months_ago(60), False)})
        self.assertEqual([(m.ident, m.dst) for m in p.moves], [("gh:o/b", lists.README)])

    def attic_doc(self, marker="<!-- origin: APIs -->"):
        return docs(attic=[e("o/a", extra=f" {marker}" if marker else "")])

    def test_revives_by_stars(self):
        for stars, dst in ((3, lists.README), (2, lists.EMERGING)):
            d = self.attic_doc()
            p = self.plan(d, {"gh:o/a": S(stars, months_ago(2), False)})
            self.assertEqual((p.moves[0].dst, p.moves[0].section), (dst, "APIs"))
            new = audit.apply_plan(d, p)
            self.assertNotIn("origin:", "\n".join(new[dst]))

    def test_hysteresis(self):
        p = self.plan(self.attic_doc(), {"gh:o/a": S(9, months_ago(20), False)})
        self.assertEqual(p.moves, [])

    def test_bad_origin_is_flagged(self):
        for marker in ("", "<!-- origin: Nowhere -->"):
            p = self.plan(self.attic_doc(marker), {"gh:o/a": S(9, months_ago(1), False)})
            self.assertEqual((p.moves, len(p.flags)), ([], 1))

    def test_duplicate_is_flagged(self):
        d = docs(emerging=[e("o/a")], readme=[e("o/a")])
        p = self.plan(d, {"gh:o/a": S(5, months_ago(1), False)})
        self.assertEqual((p.moves, len(p.flags)), ([], 1))

    def test_failed_lookup_stays(self):
        p = self.plan(docs(readme=[e("o/a")]), {})
        self.assertEqual((p.moves, p.errors), ([], 1))

    def test_websites_never_move(self):
        st = fake({})
        d = docs(websites=["- [s](https://example.org/x) - d", e("o/a")])
        audit.plan_moves(d, st, NOW)
        self.assertEqual(st.calls, [])

    def test_misplaced_website_is_flagged(self):
        d = docs(readme=["- [s](https://example.org/x) - d"])
        p = self.plan(d, {})
        self.assertEqual((p.moves, len(p.flags)), ([], 1))

    def test_apply_keeps_every_entry(self):
        d = docs(readme=[e("o/old"), e("o/keep")], emerging=[e("o/up", extra=",\nmore text."), e("o/low")],
                 attic=[e("o/back", extra=" <!-- origin: APIs -->")])
        table = {"gh:o/old": S(5, months_ago(50), False), "gh:o/keep": S(5, months_ago(1), False),
                 "gh:o/up": S(7, months_ago(1), False), "gh:o/low": S(1, months_ago(1), False),
                 "gh:o/back": S(1, months_ago(1), False)}
        p = self.plan(d, table)
        self.assertEqual(len(p.moves), 3)
        new = audit.apply_plan(d, p)

        def idents(ds):
            return sorted(lists.primary(x.lines[0])[0] for f in ds for x in lists.entries(ds[f]))
        self.assertEqual(idents(new), idents(d))
        self.assertEqual(len(idents(new)), len(set(idents(new))))
        text = "\n".join("\n".join(v) for v in new.values())
        self.assertIn(",\nmore text.", text)
        self.assertEqual(d[lists.README][4:6][0], "## APIs")     # input unchanged

    def test_site_links_reads_all_files(self):
        d = docs(readme=["- [a](https://a.example/) - d"], emerging=["- [b](https://b.example/) - d"],
                 websites=["- [c](https://c.example/) - d"], attic=["- [d](https://d.example/) - d"])
        self.assertEqual(len(audit.site_links(d)), 4)

    def test_stale_in_two_files_moves_once(self):
        d = docs(readme=[e("o/a")], emerging=[e("o/a")])
        p = self.plan(d, {"gh:o/a": S(1, months_ago(50), False)})
        self.assertEqual((len(p.moves), len(p.flags)), (1, 1))

    def test_two_moves_into_one_file_are_flagged(self):
        marked = e("o/a", extra=" <!-- origin: APIs -->")
        for d in (docs(emerging=[e("o/a")], attic=[marked]), docs(attic=[marked, marked])):
            p = self.plan(d, {"gh:o/a": S(4, months_ago(1), False)})
            self.assertEqual((len(p.moves), len(p.flags)), (1, 1))

    def test_stale_but_already_in_the_attic_is_flagged(self):
        d = docs(readme=[e("o/a")], attic=[e("o/a")])
        p = self.plan(d, {"gh:o/a": S(4, months_ago(50), False)})
        self.assertEqual((p.moves, len(p.flags)), ([], 1))

    def run_main(self, d, api, *argv):
        def api_get(url):
            return api[url.split("/repos/")[1]]
        with tempfile.TemporaryDirectory() as root:
            lists.save(d, Path(root))
            with mock.patch.object(audit, "api_get", api_get), \
                    mock.patch.object(audit, "token", lambda: "t"), \
                    mock.patch.object(sys, "argv", ["audit.py", "--root", root, *argv]), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as cm:
                audit.main()
            return lists.load(Path(root)), cm.exception.code

    def test_main_applies_moves_from_api_answers(self):
        now = datetime.now(timezone.utc).isoformat()
        d = docs(readme=[e("o/arch", extra=",\nsecond line."), e("o/fails")],
                 emerging=[e("o/berg", "codeberg.org")])
        api = {"o/arch": {"stargazers_count": 9, "pushed_at": now, "archived": True},
               "o/berg": {"stars_count": 3, "updated_at": now}}
        same, code = self.run_main(d, api)
        self.assertEqual((same, code), (d, 2))          # a report changes nothing
        new, code = self.run_main(d, api, "--apply")
        self.assertEqual(code, 2)                       # one lookup failed
        self.assertEqual([x.lines for x in lists.entries(new[lists.README])],
                         [[e("o/fails")], [e("o/berg", "codeberg.org")]])
        self.assertEqual([x.lines for x in lists.entries(new[lists.ATTIC_FILE])],
                         [[e("o/arch", extra=","), "second line. <!-- origin: APIs -->"]])
        self.assertNotIn("## APIs", new[lists.EMERGING])
        api["o/fails"] = {"stargazers_count": 1, "pushed_at": now}
        self.assertEqual(self.run_main(d, api)[1], 0)

    def test_moves_the_copy_from_its_own_section(self):
        d = docs()
        d[lists.README] = doc(Catholic_adjacent=["- [a](https://github.com/o/a) - Adjacent."],
                              Data=["- [a](https://github.com/o/a) - Data."])
        new = audit.apply_plan(d, self.plan(d, {"gh:o/a": S(1, months_ago(50), False)}))
        self.assertEqual([x.lines for x in lists.entries(new[lists.ATTIC_FILE])],
                         [["- [a](https://github.com/o/a) - Data. <!-- origin: Data -->"]])

    def test_moves_the_copy_that_qualified(self):
        # Same project twice in one section: only the second copy qualifies.
        d = docs(attic=[e("o/a", extra=" First."), e("o/b", extra=" <!-- origin: Data -->"),
                        e("o/a", extra=" Second. <!-- origin: APIs -->")])
        new = audit.apply_plan(d, self.plan(d, {i: S(5, months_ago(1), False)
                                                for i in ("gh:o/a", "gh:o/b")}))
        self.assertEqual([x.lines for x in lists.entries(new[lists.ATTIC_FILE])],
                         [[e("o/a", extra=" First.")]])
        self.assertEqual([(x.section, x.lines) for x in lists.entries(new[lists.README])],
                         [("APIs", [e("o/a", extra=" Second.")]), ("Data", [e("o/b")])])

        d = docs(emerging=[e("o/a", extra=" First."), e("o/a", extra=" Second.")])
        answers = iter([None, S(5, months_ago(1), False)])      # first lookup fails
        new = audit.apply_plan(d, audit.plan_moves(d, lambda _: next(answers), NOW))
        self.assertEqual([x.lines for x in lists.entries(new[lists.EMERGING])],
                         [[e("o/a", extra=" First.")]])

    def test_entry_without_a_link_is_flagged(self):
        for f in ("readme", "websites"):
            p = self.plan(docs(**{f: ["- https://example.org - bare address"]}), {})
            self.assertEqual((p.moves, len(p.flags)), ([], 1), f)


if __name__ == "__main__":
    unittest.main()
