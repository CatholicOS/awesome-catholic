import argparse
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import discover  # noqa: E402
import lists  # noqa: E402


def make(d, rejected=None):
    d = Path(d)
    for i, n in enumerate(lists.LIST_FILES):
        (d / n).write_text(f"# T\n\n## APIs\n\n- [r{i}](https://github.com/o/r{i}) - d\n")
    (d / "scripts").mkdir(exist_ok=True)
    if rejected is not None:
        (d / "scripts" / "rejected.txt").write_text(rejected)


class DiscoverTest(unittest.TestCase):
    def test_known_repos_reads_every_file(self):
        with tempfile.TemporaryDirectory() as d:
            make(d, "https://github.com/o/rej | 2026-12-16 | coursework\n")
            self.assertEqual(discover.known_repos(Path(d)),
                             {"o/r0", "o/r1", "o/r2", "o/r3", "o/rej"})

    def test_rejected_file_may_be_missing(self):
        with tempfile.TemporaryDirectory() as d:
            make(d)
            self.assertEqual(discover.known_repos(Path(d)), {"o/r0", "o/r1", "o/r2", "o/r3"})

    def test_open_pr_rejections_are_skipped(self):
        patch = "+https://github.com/owner/repo | 2026-12-16 | coursework"
        self.assertEqual(discover.repos_in_text(patch, plus_only=True), {"owner/repo"})

    def test_comments_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            make(d, "# see https://github.com/o/commented\n")
            self.assertNotIn("o/commented", discover.known_repos(Path(d)))

    def test_detects_repo_behind_a_proxy(self):
        for url in ("git@github.com:o/r.git", "https://github.com/o/r",
                    "http://user@127.0.0.1:8080/git/o/r", "https://github.com/o/r.git/"):
            done = mock.Mock(stdout=url + "\n")
            with mock.patch.dict(discover.os.environ, {"GITHUB_REPOSITORY": ""}), \
                    mock.patch.object(discover.subprocess, "run", return_value=done):
                self.assertEqual(discover.detect_repo(), "o/r", url)

    def test_unknown_repo_is_reported(self):
        found, errors = discover.open_pr_repos(None)
        self.assertEqual((found, len(errors)), (set(), 1))

    def test_link_in_a_rejection_reason_is_not_rejected(self):
        line = "https://github.com/me/copy | 2026-12-16 | fork of https://github.com/good/original"
        with tempfile.TemporaryDirectory() as d:
            make(d, line + "\n")
            known = discover.known_repos(Path(d))
        self.assertIn("me/copy", known)
        self.assertNotIn("good/original", known)
        self.assertEqual(discover.repos_in_text("+" + line, plus_only=True), {"me/copy"})

    def test_discover_skips_known_and_proposed_projects(self):
        found = [{"fullName": n, "stargazersCount": 1, "pushedAt": "2999-01-01T00:00:00Z"}
                 for n in ("O/R1", "o/rejected", "o/proposed", "o/new")]
        with tempfile.TemporaryDirectory() as d:
            make(d, "https://github.com/o/rejected | 2026-12-16 | coursework\n")
            (Path(d) / "kw.txt").write_text("catholic\n")
            args = argparse.Namespace(
                root=Path(d), keywords=Path(d) / "kw.txt", exclude_open_prs=True, min_stars=1,
                inactive_months=24, no_archived=True, no_forks=True, limit=10, sort="stars",
                sleep=0, quiet=True)
            with mock.patch.object(discover, "open_pr_repos", return_value=({"o/proposed"}, [])), \
                    mock.patch.object(discover, "search_repos", return_value=(found, None)):
                results, errors = discover.discover(args)
        self.assertEqual(([r["fullName"] for r in results], errors), (["o/new"], []))


if __name__ == "__main__":
    unittest.main()
