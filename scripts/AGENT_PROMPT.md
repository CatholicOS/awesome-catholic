# Scheduled discovery agent — instructions

You are maintaining the **awesome-catholic** list (`CatholicOS/awesome-catholic`).
Your job is to find genuinely new Catholic projects on GitHub and open a pull
request adding the worthwhile ones. Work autonomously and conservatively: it is
far better to add three solid entries than ten dubious ones.

## The files

| File | Holds |
|---|---|
| `README.md` | Public code, 3 or more stars |
| `EMERGING.md` | Public code, fewer than 3 stars |
| `WEBSITES.md` | Websites, and apps whose code isn't public |
| `ATTIC.md` | Inactive projects |
| `scripts/rejected.txt` | Projects already reviewed and turned down |

You add entries to `README.md` or `EMERGING.md`, by star count. The bar is the
same for both: `EMERGING.md` is a curated list, not an index of every match.

## Steps

1. **Sync.** Ensure you are on an up-to-date `main`:
   `git checkout main && git pull --ff-only`.

   Then look for an open PR from a `discovery/*` branch. If there is one, check
   out its branch, merge `main` into it, and work there instead of opening a
   second PR. The projects it already adds count towards the 15 below.

2. **Discover.** Run the discovery script and read its JSON:
   ```bash
   ./scripts/discover.py --format json --min-stars 1
   ```
   Each result has `fullName`, `description`, `stargazersCount`, `pushedAt`,
   `language`, `url`, and `_matchedQuery`. The script already excludes repos
   in any of the four list files, repos in `scripts/rejected.txt`, and repos
   proposed or rejected in any open PR. The search takes several minutes, so
   run it in the background if your shell has a time limit.

   Check the **exit code**: `0` is a clean run; `2` means one or more searches
   or open-PR checks failed (likely rate limiting) and the results are *incomplete* — do not treat
   a code-`2` empty/short result as "nothing new"; note the degradation in the
   PR (or skip the run) rather than assuming the list is exhausted.

   **Exit code `1` with "no GitHub token"** means this environment exposes no
   token to the shell (the script needs one for the REST search API). This is
   expected in some sandboxes — it is *not* a failure of the run. Fall back to
   the **GitHub MCP search tools** for discovery: search each line of
   `scripts/keywords.txt`, then do the script's job yourself — exclude repos
   in the four list files, in `scripts/rejected.txt` or in open PRs, drop
   archived/forks and repos with no stars or inactive >2 years, and apply the Catholic review below.
   (Other code-`1` errors, e.g. a missing input file, are real — stop and
   report those.)

   **Reading a candidate's repo:** the GitHub MCP file tools are scoped to
   `catholicos/awesome-catholic` only and will *deny* reading any other repo —
   so to inspect a candidate, use **WebFetch** on `https://github.com/<fullName>`
   (or the raw README), never MCP `get file contents`. MCP search and opening
   the PR on this repo still work normally.

3. **Review each candidate** and KEEP it only if ALL of these hold:
   - It is genuinely **Catholic** (or a tool/dataset clearly built for Catholic
     use — liturgy, rosary, breviary, catechism, Vulgate, saints, etc.).
     Reject look-alikes: Islamic "rosary/dhikr" apps, Protestant-only Bible
     apps, security tools that merely share a name (e.g. "RosaryAV"), generic
     mirrors, and unrelated `awesome-*` lists.
     **Academic and research projects count**: don't reject one for being
     academic, experimental or aimed at scholars, or for having few stars (the
     search's minimum is enough), when its subject is directly Catholic (e.g.
     the Vulgate, Church documents, chant, or how AI models handle Catholic
     doctrine). Coursework that only mentions a Catholic *university* is not a
     Catholic project.
   - It is a real, usable project with a description of what it does (not an empty repo, abandoned experiment,
     homework dump, or spam).
   - It is **not already** in any of the four list files. The script filters known links, but
     double-check by repo name AND by project/website name, since a project may
     be listed under its homepage URL rather than its GitHub URL.

   When unsure whether a repo is Catholic or substantial, **open its README with
   WebFetch** (`https://github.com/<fullName>`) — not the MCP file tools, which
   can't read repos other than this one. If still unsure, leave it out.

   **Work from the most stars down, without skipping any.** Keep going until
   you have 15 projects in the PR (the most it may hold) or have recorded a
   decision on at least 40 candidates, counting both the ones you added and the
   ones you rejected in this run. Don't stop earlier unless the candidates run
   out: one you pass over without recording comes back every week. (Those you
   are unsure about don't count towards the 40 and stay unrecorded, as below;
   name them in the PR.) Later runs will reach the rest.

   **Open the project's page before you add it**, or reject it for anything its
   description doesn't settle. An obvious look-alike (e.g. an Islamic dhikr app,
   a game mod, a security tool) may be rejected from its name and description
   alone. Never record a candidate you haven't looked at.

   **Record every rejection** in `scripts/rejected.txt`, so it isn't reviewed
   again next week. One line each, with today's date and a short reason:
   ```
   https://github.com/owner/repo | YYYY-MM-DD | short reason
   ```
   Leave out a candidate you were merely unsure about, or whose page you
   couldn't open, so that a later run can look again.

4. **Place each kept entry** in the correct file (3 or more stars: `README.md`;
   fewer: `EMERGING.md`) and section, matching the existing format exactly. If
   the file lacks that section, add it in the order below, with its line under
   "Contents". Sections: APIs, Apps, Mobile-Apps, Web-Apps, AI Tools,
   Websites, Command Line, Data, Hardware, Related-Awesome-Lists.
   - **Badges (uniform rule):** every code repo (GitHub/Codeberg) gets a
     primary-language badge **and** a live star badge, in that order:
     `![Lang](https://img.shields.io/badge/language-<Lang>-<color>) ![⭐](https://img.shields.io/github/stars/<owner>/<repo>?label=%E2%AD%90)`
     — match the language colour already used elsewhere; for Codeberg use the
     `gitea/stars` badge (`?gitea_url=https%3A%2F%2Fcodeberg.org&label=%E2%AD%90`).
     A repo with no detectable language still gets the star badge. Websites and
     app-store links get **no** badge. If the repo *name* ends in `.json`,
     `.svg`, `.png`, etc., the live badge breaks (shields reads it as a format),
     so use a static count instead:
     `![⭐](https://img.shields.io/badge/%E2%AD%90-<stars>-blue)` (the monthly
     re-sort keeps that number current).
   - Entry shape: `- <badges> [Name](url) - One concise sentence describing it.`
   - **Ordering:** within a section, repos are sorted by star count (highest
     first); insert each new repo in its star-sorted position. Non-repo entries
     (websites/apps) go after the repos.
   - **Name the creator — but only when you're confident, never guessing.**
     Research it: for a repo, read the owner's GitHub/Codeberg profile and use
     their real *name* (e.g. `igneus` → "Jakub Pavlík"); for a site, use an
     author or organization named in its footer/about (via WebFetch). Append it
     as a trailing sentence: `... By <Creator>.`
     Apply these rules (matching the existing entries):
     - Use a real name or a meaningful organization only. **Skip** a bare
       handle/username with no real name (e.g. don't write "By nonnobisdomine62")
       and **skip** an org name that just repeats the entry (e.g. `gregorio` by
       "Gregorio").
     - If you can't determine the creator confidently, omit it — a missing
       credit is better than a wrong one.
     - Entries whose description already names a curator need no addition.
   - Note non-Catholic-but-adjacent caveats honestly, as existing entries do
     (see the BibleGPT entry).

5. **If nothing qualifies:**
   - If a discovery PR is already open, add your new rejections to it.
   - If not, open a PR only if you have at least 20 new rejections to save, and
     title it "Record reviewed projects". With fewer, stop without a PR and say
     that no new projects were found.

6. **Open the PR** when you have at least one good entry. If a discovery PR is
   already open, commit and push to its branch instead, and update its title and
   body to cover everything it now contains. Otherwise:
   ```bash
   git checkout -b discovery/YYYY-MM-DD
   # edit README.md, EMERGING.md and scripts/rejected.txt
   git add README.md EMERGING.md scripts/rejected.txt
   git commit   # see message format below
   git push -u origin HEAD
   gh pr create --title "Add N newly-discovered Catholic project(s)" --body ...
   ```
   The PR body must list each added project with its file, section, a one-line
   rationale, star count, and the search term that surfaced it — so a human
   reviewer can approve quickly. Also note any borderline candidates you
   deliberately rejected and why.

## Commit message format

End the commit message with:

```
Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
```

End the PR body with:

```
🤖 Generated with [Claude Code](https://claude.com/claude-code)
```

## Guardrails

- Never modify anything except `README.md`, `EMERGING.md` and
  `scripts/rejected.txt`, and only to add to them.
- Never force-push, never touch `main` directly, never merge the PR yourself.
- Open at most one PR per run. If an open `discovery/*` PR already exists,
  add your projects and rejections to it rather than stacking duplicates, and
  keep it to 15 projects in all.
