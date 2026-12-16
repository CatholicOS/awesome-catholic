# Split Lists Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split the list into `README.md`, `EMERGING.md`, `WEBSITES.md` and `ATTIC.md`, and teach the scripts and agents to work with all four.

**Architecture:** A new module, `scripts/lists.py`, owns the file set, entry parsing and moves. `audit.py`, `sort.py` and `discover.py` use it and keep their command-line roles. Moves are worked out in memory on a dict of file name to lines, then all files are written.

**Tech Stack:** Python 3.10+ standard library, `unittest`, GitHub and Codeberg REST APIs.

**Spec:** `docs/superpowers/specs/2026-12-16-split-lists-design.md`

## Global Constraints

- Standard library only; Python 3.10+.
- Star threshold for the README: 3. Attic after 36 months without a push or when archived; revival on a push within 12 months.
- `README.md` never demotes. Stale beats promotion. `WEBSITES.md` entries never move automatically.
- Moves never change an entry's text, except adding or stripping `<!-- origin: Section -->`.
- A failed lookup leaves the entry in place; `audit.py` then exits with 2. `sort.py` writes nothing if any lookup fails.
- At most 15 new projects per discovery PR; a rejections-only PR needs at least 20 new rejections; discovery searches from 1 star.
- Tests use no network. Run them with `python3 -m unittest discover -s tests -v`.
- Leave `.serena/project.yml` and `.semgrep/` out of every commit.
- Commits end with the `Co-Authored-By` and `Claude-Session` lines.

## Review Focus

1. The project is already listed in the destination file: don't move it, flag it. (Task 2)
2. An entry runs over several lines: all of them move together. (Task 1)
3. An Attic entry's origin marker is missing or names an unknown section: it stays and is flagged. (Task 2)
4. One of the four files is missing: clear error, nothing written. (Task 1)
5. A Codeberg project reaches 3 stars: promoted like a GitHub one. (Task 2)

## Files

| File | Change |
|---|---|
| `scripts/lists.py` | New: files, parsing, sections, moves, API access |
| `scripts/audit.py` | Plans moves across files; the link check reads all files |
| `scripts/sort.py` | Sorts every file |
| `scripts/discover.py` | Skips projects in all files and rejected ones |
| `scripts/rejected.txt` | New: comment header only |
| `tests/test_lists.py`, `test_audit.py`, `test_sort.py`, `test_discover.py` | New |
| `README.md`, `EMERGING.md`, `WEBSITES.md`, `ATTIC.md` | Migrated |
| `scripts/README.md`, `AGENT_PROMPT.md`, `MAINTENANCE_PROMPT.md` | Updated |

**Before Task 1:** PRs #50 and #51 must be merged. Then merge `origin/main` into `feat/split-lists`.

---

### Task 1: Shared list module

**Files:** Create `scripts/lists.py`, `tests/test_lists.py`

**Interfaces, produced:**

```python
README, EMERGING, WEBSITES, ATTIC_FILE = "README.md", "EMERGING.md", "WEBSITES.md", "ATTIC.md"
LIST_FILES = (README, EMERGING, WEBSITES, ATTIC_FILE)
ATTIC = "Attic"           # the one section of ATTIC.md
STAR_THRESHOLD = 3
SECTIONS: tuple[str, ...] # today's README order, "APIs" to "Christian and Faith-Related"
SECTION_INTROS: dict[str, str]  # today's intro text of the last two sections

Docs = dict[str, list[str]]

class Entry(NamedTuple):
    section: str
    start: int            # index of the "- " line
    lines: list[str]      # the bullet and its continuation lines

def load(root: Path) -> Docs          # SystemExit naming any missing file
def save(docs: Docs, root: Path) -> None
def entries(lines: list[str]) -> list[Entry]     # skips the Contents section and text before the first "## "
def primary(line: str) -> tuple[str | None, str | None, str | None]   # moved from audit.py
def remove_entry(lines: list[str], ident: str) -> tuple[list[str], list[str]]  # (new lines, entry lines)
def add_entry(lines: list[str], section: str, entry: list[str]) -> list[str]
def drop_empty_sections(lines: list[str]) -> list[str]
def token() -> str | None             # moved from audit.py
def api_get(url: str) -> object       # moved from audit.py
```

`IMG`, `LINK`, `GH` and `CB` also move here from `audit.py`. `sort.py` has an older `LINK` that stops at the first `)`; it goes away in Task 3.

- [ ] **Step 1: Write the failing tests** in `tests/test_lists.py` (it puts `scripts/` on `sys.path`), using this fixture:

```python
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
```

| Test | Asserts |
|---|---|
| `test_entries` | sections are `["APIs", "APIs", "Data"]`; the first entry has 2 lines |
| `test_primary` | idents are `gh:o/one`, `url:https://example.org/a_(b)`, `cb:o/two` |
| `test_remove_takes_continuation_lines` | removing `gh:o/one` returns both lines and leaves neither behind |
| `test_add_to_existing_section` | the new entry is the last one in `Data` |
| `test_add_creates_section_in_order` | adding to `Web-Apps` puts `## Web-Apps` between `APIs` and `Data`, and `- [Web Apps](#web-apps)` between their contents lines |
| `test_add_creates_intro` | adding to `Catholic-adjacent` also adds its `SECTION_INTROS` text |
| `test_drop_empty_sections` | after removing `cb:o/two`, both `## Data` and its contents line are gone; sections with text but no entries ("What We Include", "Credits") stay |
| `test_load_missing_file` | `SystemExit` naming `EMERGING.md` |
| `test_save_round_trip` | `load` then `save` leaves all four files byte-identical |

- [ ] **Step 2:** Run the tests. Expected: FAIL, no module named `lists`.
- [ ] **Step 3:** Implement `scripts/lists.py`. Contents labels replace hyphens with spaces, except `Catholic-adjacent`. `drop_empty_sections` removes only sections named in `SECTIONS`. `add_entry` leaves existing lines untouched.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: add shared module for the list files`

---

### Task 2: Moves across files in audit.py

**Files:** Modify `scripts/audit.py`; create `tests/test_audit.py`

**Interfaces, consumed:** everything from Task 1. **Produced:**

```python
class Status(NamedTuple):
    stars: int
    pushed: datetime | None
    archived: bool

class Move(NamedTuple):
    ident: str
    name: str
    src: str              # file name
    dst: str              # file name
    section: str          # destination section, or the origin section for Attic moves
    detail: str           # "archived", a push date, or "3 stars"

class Plan(NamedTuple):
    moves: list[Move]
    flags: list[str]
    errors: int
    sites: int

def repo_status(ident: str) -> Status | None      # None when the lookup fails
def plan_moves(docs: Docs, status: Callable[[str], Status | None], now: datetime,
               months: float = 36, revive_months: float = 12) -> Plan
def apply_plan(docs: Docs, plan: Plan) -> Docs     # returns new docs, input unchanged
def site_links(docs: Docs) -> list[tuple[str, str, str]]   # now reads every file
```

- [ ] **Step 1: Write the failing tests**, with a fake `status` function and `now = 2026-12-16 UTC`:

| Test | Asserts |
|---|---|
| `test_promotes_at_three` | an `EMERGING.md` entry with 3 stars moves to the same README section; with 2 it stays |
| `test_promotes_codeberg` | the same for a `cb:` entry |
| `test_readme_never_demotes` | a README entry with 0 stars and a recent push doesn't move |
| `test_stale_beats_promotion` | 5 stars and a push 40 months ago: `EMERGING.md` to `ATTIC.md`, with the origin marker |
| `test_archived_goes_to_attic` | archived with a recent push: moved, detail `archived` |
| `test_excluded_sections_do_not_age` | a stale entry in either of the last two sections doesn't go to the Attic, but is promoted at 3 stars |
| `test_revives_by_stars` | a push 2 months ago: 3 stars goes to `README.md`, 2 to `EMERGING.md`, marker stripped |
| `test_hysteresis` | an Attic entry pushed 20 months ago stays |
| `test_bad_origin_is_flagged` | missing or unknown origin: no move, one flag |
| `test_duplicate_is_flagged` | already in the destination: no move, one flag |
| `test_failed_lookup_stays` | `None` status: no move, `errors == 1` |
| `test_websites_never_move` | no status call is made for any `WEBSITES.md` entry |
| `test_misplaced_website_is_flagged` | a README entry whose main link isn't a repo: one flag, no move |
| `test_apply_keeps_every_entry` | a mix of all moves: the same idents before and after, each exactly once, text equal once markers are stripped |
| `test_site_links_reads_all_files` | one site link per file gives 4 results |

- [ ] **Step 2:** Run the tests. Expected: FAIL, `plan_moves` not defined.
- [ ] **Step 3:** Implement. `repo_status` reads `stargazers_count` on GitHub and `stars_count` on Codeberg. Replace `--readme` with `--root` (default: the repository). The text report has the headings `Emerging -> README`, `Stale -> Attic` and `Attic -> active`; JSON has `moves`, `flags`, `check_errors` and `sites` or `sites_unchecked`. With `--apply`, call `drop_empty_sections` on every changed file, then `save`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: move entries between the list files`

---

### Task 3: Sort every file

**Files:** Modify `scripts/sort.py`; create `tests/test_sort.py`

**Interfaces, consumed:** `lists.load`, `save`, `primary`, `api_get`, `LIST_FILES`. **Produced:**

```python
def sort_lines(lines: list[str], stars: Callable[[str], int | None]) -> tuple[list[str], int, list[str]]
# (new lines, badges added, idents whose lookup failed)
```

- [ ] **Step 1: Write the failing tests:**

| Test | Asserts |
|---|---|
| `test_orders_by_stars` | star counts 1, 5, 3 and one website come out as 5, 3, 1, website |
| `test_idempotent` | sorting twice equals sorting once |
| `test_keeps_paragraphs` | a section with two paragraphs and no entries keeps the blank line between them |
| `test_failure_writes_nothing` | when one lookup in `ATTIC.md` fails, `main` exits with an error and all four files are unchanged |
| `test_url_with_parentheses` | `[a](https://example.org/a_(b))` is unchanged |

- [ ] **Step 2:** Run the tests. Expected: FAIL, `sort_lines` not defined.
- [ ] **Step 3:** Implement, replacing the script's own `token`, `api`, `LINK` and `repo_of`. Today blank lines in a section's intro are dropped; keep them.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: sort every list file`

---

### Task 4: Discovery skips all files and rejections

**Files:** Modify `scripts/discover.py`; create `scripts/rejected.txt`, `tests/test_discover.py`

**Interfaces, produced:** `def known_repos(root: Path) -> set[str]`: repositories linked in the four files or in `scripts/rejected.txt`.

Line format in `scripts/rejected.txt`, explained in its `#` header along with "delete a line to make the project eligible again":

```
https://github.com/owner/repo | 2026-12-16 | short reason
```

- [ ] **Step 1: Write the failing tests:**

| Test | Asserts |
|---|---|
| `test_known_repos_reads_every_file` | one repo in each file and one rejected: all 5 returned |
| `test_rejected_file_may_be_missing` | no error; the 4 listed repos are returned |
| `test_open_pr_rejections_are_skipped` | `repos_in_text` with `plus_only=True` finds `owner/repo` in the added line `+https://github.com/owner/repo \| 2026-12-16 \| coursework` |
| `test_comments_are_ignored` | a link on a `#` line of `rejected.txt` isn't returned |

- [ ] **Step 2:** Run the tests. Expected: FAIL, `known_repos` not defined.
- [ ] **Step 3:** Implement. Replace `--readme` with `--root`. `discover` uses `known_repos` plus the existing open-PR check.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: skip listed and rejected projects in discovery`

---

### Task 5: Migrate the list and update the instructions

**Files:** the four list files, `scripts/README.md`, `scripts/AGENT_PROMPT.md`, `scripts/MAINTENANCE_PROMPT.md`

- [ ] **Step 1:** Save the current `README.md` outside the repository as the reference copy.
- [ ] **Step 2:** Write a one-off migration script outside the repository, built on `scripts/lists.py`. Attic section to `ATTIC.md`; non-repository entries to `WEBSITES.md`; repositories under 3 stars to `EMERGING.md`; the rest stays. `liberius.net` and the St. Isidore e-book library go under `Websites`. Any failed star lookup aborts it.
- [ ] **Step 3:** Write the top of each file. The README gets the "More lists" block from the spec, before its first `##`. Each other file gets a title, one line on what it holds, a link back and, except the Attic, a contents list. Update "What We Include" with the four files and the 3-star rule, and point README links to moved sections at their new file.
- [ ] **Step 4:** Compare with the reference copy. Expected: the same 226 entries (or the count at the time), each exactly once, with identical text including continuation lines.
- [ ] **Step 5:** Run `sort.py`, then `sort.py` again. Expected: no changes the second time, and the Step 4 comparison still passes, ignoring star badges.
- [ ] **Step 6:** Run `audit.py --check-sites`. Expected: exit 0, no promotions, the same number of site links as before. Check that every relative link and `#anchor` in the four files resolves.
- [ ] **Step 7:** Update `AGENT_PROMPT.md`: `--min-stars 1`; file chosen by stars; same bar for both files; rejections and their two PR rules; at most 15 projects, highest stars first, the rest not marked rejected; allowed files are `README.md`, `EMERGING.md` and `scripts/rejected.txt`. The no-token fallback also covers all files and starts at 1 star.
- [ ] **Step 8:** Update `MAINTENANCE_PROMPT.md`: the three kinds of move, all four files, promotions listed in the PR body. Update `scripts/README.md` to match, including the tests.
- [ ] **Step 9:** Run the whole test suite and a full `discover.py --min-stars 1`. Expected: PASS; exit 0 with no listed project among the candidates.
- [ ] **Step 10:** Commit: `feat: split the list into four files`

---

### Task 6: Pull request and hand-over

- [ ] **Step 1:** Push and open one PR describing the layout, the moves, the entry counts per file and the checks run.
- [ ] **Step 2:** After the merge, and only with the maintainer's approval, update the weekly cloud task's stored prompt: `--min-stars 1`, and the allowed files from Task 5.
