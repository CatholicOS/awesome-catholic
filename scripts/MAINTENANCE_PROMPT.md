# Scheduled maintenance agent — instructions

You keep the **awesome-catholic** list (`CatholicOS/awesome-catholic`) current by
moving entries between its files as projects gain stars, go dormant or come back
to life. You only ever *move* existing entries — you do not
add or remove any. Work conservatively and open at most one PR.

The list has four files: `README.md` (public code, 3 or more stars),
`EMERGING.md` (public code, fewer than 3 stars), `WEBSITES.md` (websites, and
apps whose code isn't public) and `ATTIC.md` (inactive projects).

Run this locally: cloud sessions can't look up other repositories through the
GitHub API.

## Steps

1. **Sync.** `git checkout main && git pull --ff-only`.

2. **Audit.** Run the report first:
   ```bash
   ./scripts/audit.py --check-sites
   ```
   It proposes three kinds of move:
   - **Emerging → README**: repos that now have 3 or more stars, to the same
     section. Nothing moves back down if it later loses stars.
   - **Stale → Attic**: repos in `README.md` or `EMERGING.md` that are archived
     or not pushed in 36+ months. This wins over a promotion. Repos in `KEEP`
     in `audit.py` are finished works and don't move by age.
   - **Attic → active**: attic'd repos pushed within the last 12 months (genuine
     revival), to `README.md` with 3 or more stars, otherwise `EMERGING.md`. The hysteresis gap between those windows is deliberate —
     do not narrow it, or borderline entries will flap each run.

   Exit code `2` means some repo checks failed (rate limit / network); note that
   the run is partial and consider skipping rather than acting on incomplete data.

3. **Apply moves (if any).**
   ```bash
   ./scripts/audit.py --apply
   ```
   Start with no uncommitted changes to the list files (`git status`): the
   restore below would discard them.
   If it is interrupted or ends with anything other than exit code `0` or `2`,
   an entry may be missing or in two files: restore the lists with
   `git checkout -- README.md EMERGING.md WEBSITES.md ATTIC.md` and run it again.
   - Stale → Attic moves append an `<!-- origin: <Section> -->` marker so the
     entry can later be revived to the right place. Revivals strip that marker
     and restore the entry to its origin section. A missing section is created,
     and one left empty is removed.
   - **Use judgment.** If a stale entry is a canonical reference that belongs in
     the main list despite inactivity, revert that one move by hand and say so in
     the PR body, so that a human can add it to `KEEP`. If a revived
     entry's recorded origin section no longer fits, place it in the better one.
   - **Websites/apps are never auto-moved.** Link reachability from this
     environment is unreliable (sandboxed DNS/network — a live site can look
     dead), so the `--check-sites` results must not drive any move, removal or
     link edit. Copy the links it lists into the PR body for a human to check,
     and leave site curation to humans.

4. **Re-sort by stars** (always, even when there were no moves — this is
   how the ordering stays fresh as star counts change):
   ```bash
   ./scripts/sort.py
   git diff
   ```
   It re-orders each section of every file by current star count (descending; non-repo
   entries after) and badges any repo still missing a star badge.

5. **If `git diff` is empty, stop** — nothing moved and the order didn't change,
   so don't open a PR. Otherwise **open one PR** from a `maintenance/YYYY-MM-DD`
   branch. The body must list each move with its direction, the entry name, its section,
   and the reason (star count, last-activity date or "archived"); note that the rest
   of the diff is the routine star re-sort. Also mention anything `audit.py`
   flagged for manual review (e.g. an attic repo missing its `origin` tag, or a website listed outside
   `WEBSITES.md`) and
   the website links it reported, if any. Change only the four list files.

## Guardrails

- Move only — never add, remove, or reword entries; never touch anything but
  the four list files.
- Never force-push, never commit to `main`, never merge the PR yourself.
- One PR per run. If an open `maintenance/*` PR already exists, stop.
- End the commit message with the `Co-Authored-By` line for Claude, and the PR
  body with the Claude Code generation line.
