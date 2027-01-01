# Discovery tooling

Helpers for keeping the awesome-catholic list growing. The list has four files:

| File | Holds |
|---|---|
| `README.md` | Public code, 3 or more stars |
| `EMERGING.md` | Public code, fewer than 3 stars |
| `WEBSITES.md` | Websites, and apps whose code isn't public |
| `ATTIC.md` | Inactive projects |

[`lists.py`](lists.py) reads, edits and writes them for the other scripts.

## `discover.py`

Searches GitHub for Catholic projects, removes anything already linked from
the four list files or turned down before, applies quality filters, and prints the remaining
candidates for review.

### Requirements

- Python 3.10+ (standard library only — no third-party packages, no `gh` CLI).
- A GitHub token in `GH_TOKEN` or `GITHUB_TOKEN`. Any token works for searching
  public repos; the unauthenticated search API is too rate-limited (10 req/min)
  to use. Locally you can do `export GH_TOKEN=$(gh auth token)` if you have the
  CLI, or use a fine-grained PAT.

### Usage

```bash
# Markdown review list with default filters (>=2 stars, active in last 24 mo)
./scripts/discover.py

# Stricter: only well-established repos
./scripts/discover.py --min-stars 10

# Machine-readable output (used by the scheduled agent)
./scripts/discover.py --format json

# Widen the activity window and include archived repos
./scripts/discover.py --inactive-months 48 --no-no-archived
```

Run `./scripts/discover.py --help` for the full set of options.

### Authentication

The script calls the GitHub REST API directly and reads its token from
`GH_TOKEN` / `GITHUB_TOKEN`, so it runs unattended (CI, remote agents) wherever
a token is present — no `gh` CLI required. It preflight-checks the token
(`GET /rate_limit`) and exits with a clear message if it's missing or rejected.

### Dedup & exit codes

Candidates already linked from the four list files are skipped, and so are repos
already proposed in any **open pull request** — so back-to-back runs won't stack
duplicate PRs for the same find before the first one merges.

Projects that were reviewed and turned down are kept in
[`rejected.txt`](rejected.txt) with the date and reason, and are skipped too.
Delete a line to make that project eligible again. If you turn down a project in
a discovery PR, move its link there, or a later run may propose it again.

Exit `0` is a clean run; `2` means some searches or open-PR checks failed (e.g. rate limiting) and
the output is incomplete; `1` is a fatal error (missing/unauthenticated `gh` or
missing input files).

### Tuning the search

Edit [`keywords.txt`](keywords.txt) to add or refine search terms. Each non-blank,
non-comment line is one GitHub repo-search query, so search qualifiers
(`topic:catholic`, `in:name,description`, etc.) work. Keep the list multilingual —
many Catholic projects come from Italian, Spanish, Portuguese and French authors.

### Expect false positives

Keyword search is broad on purpose: "rosary" also matches some non-Catholic apps,
and project names occasionally collide (e.g. a security tool named "RosaryAV").
The output is a *candidate* list for a human (or the review agent) to judge — it
is not meant to be added verbatim.

## `audit.py`

Keeps the list current by moving entries between the files, based on each
backing repo's stars and last push date (same token/auth as `discover.py`).

```bash
./scripts/audit.py             # report proposed moves (no changes)
./scripts/audit.py --apply     # perform the repo moves in the list files
./scripts/audit.py --check-sites   # also report on website links
./scripts/audit.py --months 24 --revive-months 6   # tune the thresholds
```

- **Emerging → README**: repos that reach 3 stars, to the same section. Nothing
  moves back down.
- **Stale → Attic**: `README.md` and `EMERGING.md` repos archived or not pushed
  in `--months` months (default 36). Finished works that need no updates, such
  as a complete Bible text, can be listed in `KEEP` in `audit.py`: they never
  move by age, only when archived.
- **Attic → active**: attic'd repos pushed within `--revive-months` months
  (default 12), to `README.md` or `EMERGING.md` by star count. The gap between the two windows is **hysteresis** — it stops
  entries near the threshold from flapping in and out each run.
- Attic moves record an `<!-- origin: <Section> -->` marker so revival is
  deterministic. Websites/apps are never moved — reachability from the run
  environment is unreliable (sandboxed DNS can make a live site look dead), so
  they're curated by hand.
- `--check-sites` probes website links, including those inside descriptions,
  and **only reports** what it finds; it never moves anything or affects the
  exit code. If a server omits its intermediate certificate, the script fetches
  it from the link in the certificate, as browsers do, and still verifies the
  chain up to a trusted system root. If a link gets no answer, it tries the
  `http://` and `www.` variants. Check "blocked / error" links (403, 999...) in
  a real browser before drawing any conclusion.
  The whole check stops after 3 minutes; links it didn't get to are listed as
  "not checked".

## Entry format

Each code-repo entry carries two badges — a language badge and a **live star
badge** (`shields.io/github/stars/...`, or `gitea/stars` for Codeberg) — then
the link, description, and `By <Creator>.` Websites/apps have no badge. Within
each section, repos are ordered by star count (highest first) and non-repo
entries follow. The star badges are live, but the *order* is a snapshot,
refreshed by `sort.py` (run monthly by the maintenance agent).

## `sort.py`

Re-orders each section of every list file by current star count (descending; non-repo entries
after) and adds a live star badge to any repo still missing one. Idempotent —
run it any time to refresh the ordering as star counts drift.

```bash
./scripts/sort.py
```

The monthly maintenance run executes this after `audit.py --apply`, so the
list's order stays fresh without manual upkeep. Same token resolution as the
other scripts.

## Tests

```bash
python3 -m unittest discover -s tests
```

They need no network or token. Run them after changing any script.

## Scheduled agents

Two scheduled Claude Code agents run against this repo, each opening a PR you
review:

- **Discovery** (weekly) runs `discover.py`, vets candidates, and adds new
  Catholic projects — see [`AGENT_PROMPT.md`](AGENT_PROMPT.md).
- **Maintenance** (monthly) runs `audit.py --apply` then `sort.py` — proposing
  moves between the files and re-sorting by stars — see
  [`MAINTENANCE_PROMPT.md`](MAINTENANCE_PROMPT.md).
