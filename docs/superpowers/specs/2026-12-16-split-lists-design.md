# Splitting the list into four files

Status: approved by the maintainer on 2026-12-16.

## Why

The README mixes established open-source projects with websites, commercial
apps, very small projects and a long list of inactive ones. The maintainer wants:

- a clean README of open-source Catholic projects with 3 or more stars;
- a place where interesting low-star Catholic projects can be discovered, and
  from which they move up once they reach 3 stars;
- websites and closed-source or commercial projects listed separately.

## Goals

- A visitor to the README sees established projects first and can reach the
  other lists in one click.
- Promotion at 3 stars happens through the existing monthly maintenance PR.
- Nothing already listed is lost or reworded by the split.

## Non-goals

- Generating the pages from a data file.
- Changing which projects are Catholic enough to list.
- Fixing where the maintenance job runs. Cloud sessions cannot look up other
  repositories through the GitHub API, so it has to run locally.

## What would make this a failure

- The low-star list fills up with noise: it is curated, not an index.
- Projects bounce back and forth between files.
- A failed lookup moves, drops or duplicates an entry.

## The four files

All at the repository root.

| File | Holds | Entries today |
|---|---|---|
| `README.md` | Public code, 3+ stars | 129 |
| `EMERGING.md` | Public code, under 3 stars | 30 |
| `WEBSITES.md` | Websites, and apps whose code isn't public | 37 |
| `ATTIC.md` | Inactive projects, as in today's Attic section | 30 |

(Counted on 2026-12-16; the migration uses the star counts at the time.)

- "Public code" means the entry's main link is a GitHub or Codeberg repository.
  A licence is not required: 61 listed repositories have none that GitHub
  detects.
- The README, `EMERGING.md` and `WEBSITES.md` use the same section names, and
  each shows only the sections it has entries for. `ATTIC.md` stays one list.
- "Catholic-adjacent" and "Christian and Faith-Related" follow the same split.
  As today, their entries are never moved to the Attic for age.
- Near the top, the README links to the other three files with a line on each.
  Each of the other files says what it holds and links back.
- The README keeps "What We Include", updated to explain the files and the
  3-star rule, and "Credits".
- `liberius.net` and the St. Isidore e-book library, now under Command Line,
  are websites and go under Websites in `WEBSITES.md`.

Sketch of the top of the README:

```
# Awesome-Catholic
A curated list of Catholic projects, libraries, software and websites.

More lists:
[Emerging projects](EMERGING.md): promising projects with fewer than 3 stars
[Websites and apps](WEBSITES.md): websites, closed-source and commercial apps
[Attic](ATTIC.md): projects that are no longer active
```

## How entries move

Decided monthly by `audit.py`, applied with `--apply`, reviewed in the PR.

| From | To | When |
|---|---|---|
| `EMERGING.md` | `README.md`, same section | 3+ stars |
| `README.md` or `EMERGING.md` | `ATTIC.md` | archived, or no push for 36 months (as today) |
| `ATTIC.md` | `README.md` if 3+ stars, else `EMERGING.md` | push in the last 12 months (as today) |

- A promoted project stays in the README even if it drops below 3 stars.
- If a project is both stale and at 3+ stars, it goes to the Attic.
- The `<!-- origin: Section -->` marker stays as it is. The file is decided by
  the star count when the project is revived.
- If the destination file lacks the section, it is created in the usual order
  and added to that file's contents list.
- `WEBSITES.md` entries never move automatically.
- An entry whose lookup fails stays where it is, and the run exits with 2, as
  today. All files are written only after every move has been worked out.

## Discovery

- The weekly search starts at 1 star. New finds go to `README.md` or
  `EMERGING.md` by star count. The bar is the same for both: directly Catholic,
  usable and described. A 0-star project can still be suggested by hand.
- Duplicates are checked against all four files and open PRs.
- **Rejections are remembered.** Starting at 1 star raises the candidates from
  about 98 to about 620, mostly noise, and the agent would otherwise review the
  same ones every week. A plain text file, `scripts/rejected.txt`, holds one
  repository link per line with the date and a short reason. The search skips those
  repositories. Deleting a line makes the project eligible again, so a wrong
  rejection is visible and easy to undo.
- **How rejections reach `main`.** They go in the same PR as the new projects,
  or are added to the discovery PR that is already open. Because each line holds
  a full link, the search also skips rejections in open PRs. If a run finds
  nothing to add, it opens a PR only when it has at least 20 new rejections to
  save; otherwise it opens none, as today, and those few are reviewed again.
- **Projects the maintainer turns down.** Moving the entry's link to
  `scripts/rejected.txt` stops it from being proposed again. If it is only
  deleted, or the PR is closed, a later run may propose it again.
- A PR adds at most 15 projects, highest stars first, so it stays reviewable.
  Candidates not reached yet are left for later runs and not marked rejected.

## Other scripts and instructions

- `sort.py` sorts and badges every file. If any star lookup fails it writes
  nothing, as today.
- `audit.py --check-sites` covers all four files.
- `AGENT_PROMPT.md`, `MAINTENANCE_PROMPT.md` and `scripts/README.md` describe
  the new files, and the agents may edit the files their job needs.
- The stored prompt of the weekly cloud task says `--min-stars 3` and "only
  modify README.md". It has to change when this is merged, with the
  maintainer's approval.

## Approaches considered

- **A. Separate Markdown files moved by the existing scripts. Chosen** by the
  maintainer: a clean README, plain Markdown for contributors, and it builds on
  what already works. Cost: every script has to read several files.
- **B. One data file that generates the pages.** Simplest moves, but the whole
  list must be converted and contributors would edit data, not the page.
- **C. One README with collapsible sections.** Least work, but the README stays
  long and small projects stay hidden.

## Decided by the maintainer

Approach A; a curated low-star list; the Attic in its own file; the 3-star
threshold; websites and closed-source projects in their own file.

## Proposed by Claude, open to correction

No automatic demotion; public code as the test for the README; file names; the
rejections file and how it is saved; 15 projects per PR; moving the two Command Line websites.

## Left to the builder

How the scripts share code, command-line options, and the wording of the intro
lines.

## Delivery and checks

- One PR with the scripts, instructions and migrated files together, so the
  scripts never run against a layout they don't know. It starts after PRs #50
  and #51 are merged.
- The migration is checked by comparing entries before and after: same entries,
  each exactly once, text unchanged apart from star badges and order.
- Moves between files are covered by automated tests that need no network, the
  first in this repository, because a mistake there would lose entries.
