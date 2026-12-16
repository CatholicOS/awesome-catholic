import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
