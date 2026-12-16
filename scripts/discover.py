#!/usr/bin/env python3
"""Discover candidate Catholic projects on GitHub for the awesome-catholic list.

Runs a set of GitHub searches (see ``keywords.txt``), drops anything already
linked from any of the four list files, already rejected
(``scripts/rejected.txt``), *or* already proposed in an open pull request,
applies basic quality filters (stars, recency, archived/fork status), and
prints the remaining candidates as a Markdown review list or as JSON.

Talks to the GitHub REST API directly (no `gh` CLI dependency), so it runs
anywhere Python does — locally or in a sandboxed agent environment. It reads a
token from ``GH_TOKEN`` or ``GITHUB_TOKEN``; authentication is required because
the unauthenticated search API is rate-limited to 10 requests/minute.

Exit codes:
    0  success
    1  fatal error (no/invalid token, missing input files)
    2  partial run: one or more searches failed (e.g. rate limiting); the
       printed results may be incomplete

Examples:
    ./scripts/discover.py                       # Markdown report, default filters
    ./scripts/discover.py --min-stars 5         # only repos with >=5 stars
    ./scripts/discover.py --format json         # machine-readable, for the agent
    ./scripts/discover.py --inactive-months 36  # widen the recency window
"""

from __future__ import annotations

import argparse
import functools
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import lists

REPO_ROOT = lists.REPO_ROOT
REJECTED_FILE = "scripts/rejected.txt"
# "https://github.com/owner/repo | date | reason", also as an added diff line.
REJECTED_LINE_RE = re.compile(r"\+?\s*https?://\S+\s*\|")
DEFAULT_KEYWORDS = Path(__file__).resolve().parent / "keywords.txt"

# Anything that can go wrong while fetching or decoding a response, including a
# connection that drops part-way through the body. URLError is an OSError.
FETCH_ERRORS = (OSError, http.client.HTTPException, ValueError)

API_ROOT = "https://api.github.com"

# Matches the owner/repo of any github.com link, ignoring the scheme and any
# trailing path, query string, ".git" suffix or punctuation.
GH_LINK_RE = re.compile(
    r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.IGNORECASE
)

# github.com paths that look like "owner/repo" but aren't repositories.
NON_REPO_OWNERS = {"topics", "sponsors", "marketplace", "features", "about",
                   "settings", "orgs", "users", "search"}

# GitHub's authenticated search API allows ~30 requests/minute; pause between
# queries so a full keyword sweep stays comfortably under that ceiling.
DEFAULT_SLEEP = 2.5

# REST `sort` values differ slightly from the gh CLI's; "best-match" means
# "omit the sort parameter".
SORT_PARAM = {"stars": "stars", "forks": "forks", "updated": "updated",
              "best-match": ""}


@functools.lru_cache(maxsize=1)
def token() -> str | None:
    """A GitHub token from the environment, the gh CLI, or git's credential
    helper — so the script self-authenticates wherever credentials exist.
    Resolved once and cached (credential probing can spawn subprocesses)."""
    env = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if env == "proxy-injected":
        return None  # proxy injects the real token; don't pass the sentinel or run fallbacks
    if env:
        return env
    try:
        p = subprocess.run(["gh", "auth", "token"], capture_output=True,
                            text=True, timeout=10)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
    except Exception:
        pass
    try:
        p = subprocess.run(["git", "credential", "fill"], capture_output=True,
                           text=True, timeout=10,
                           input="protocol=https\nhost=github.com\n\n")
        for line in p.stdout.splitlines():
            if line.startswith("password="):
                return line[len("password="):] or None
    except Exception:
        pass
    return None


def api_get(path: str, params: dict | None = None,
            accept: str = "application/vnd.github+json") -> object:
    """GET a GitHub REST endpoint and return the parsed JSON.

    Raises urllib.error.HTTPError / URLError on failure.
    """
    url = API_ROOT + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url)
    req.add_header("Accept", accept)
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "awesome-catholic-discover")
    tok = token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_keywords(path: Path) -> list[str]:
    keywords: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            keywords.append(line)
    return keywords


def normalize_repo(full_name: str) -> str:
    """Normalize an ``owner/repo`` string for set comparison."""
    name = full_name.strip().lower().rstrip("/").rstrip(".")
    if name.endswith(".git"):
        name = name[:-4]
    return name


def repos_in_text(text: str, plus_only: bool = False) -> set[str]:
    """Extract every ``owner/repo`` referenced by a github.com link in ``text``.

    When ``plus_only`` is set, only added lines of a unified diff (those that
    start with ``+`` but not ``+++``) are considered.
    """
    found: set[str] = set()
    for line in text.splitlines():
        if plus_only and not (line.startswith("+") and not line.startswith("+++")):
            continue
        if REJECTED_LINE_RE.match(line):
            line = line.split("|", 1)[0]     # the reason may link to other repos
        for match in GH_LINK_RE.findall(line):
            repo = normalize_repo(match)
            owner, _, name = repo.partition("/")
            if owner in NON_REPO_OWNERS or not name:
                continue
            found.add(repo)
    return found


def known_repos(root: Path) -> set[str]:
    """Repositories linked in the four list files or in the rejected list."""
    found: set[str] = set()
    for lines in lists.load(root).values():
        found |= repos_in_text("\n".join(lines))
    rejected = Path(root) / REJECTED_FILE
    if rejected.is_file():
        kept = [l for l in rejected.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.lstrip().startswith("#")]
        found |= repos_in_text("\n".join(kept))
    return found


def ensure_auth() -> None:
    """Exit unless a usable GitHub token is present."""
    _proxy = any(os.environ.get(k) == "proxy-injected" for k in ("GH_TOKEN", "GITHUB_TOKEN"))
    if not token() and not _proxy:
        sys.exit(
            "error: no GitHub token found. Set GH_TOKEN or GITHUB_TOKEN — the "
            "REST search API requires authentication."
        )
    try:
        api_get("/rate_limit")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            sys.exit("error: GitHub token was rejected (HTTP "
                     f"{exc.code}). Check GH_TOKEN/GITHUB_TOKEN.")
    except FETCH_ERRORS:
        pass  # transient network issue; let the real queries surface it


def normalize_item(item: dict) -> dict:
    """Map a REST search-result item to the stable shape the rest of the
    script (and the JSON consumed by the agent) expects."""
    return {
        "fullName": item.get("full_name", ""),
        "description": item.get("description"),
        "stargazersCount": item.get("stargazers_count", 0),
        "pushedAt": item.get("pushed_at", ""),
        "updatedAt": item.get("updated_at", ""),
        "language": item.get("language"),
        "url": item.get("html_url", ""),
        "isArchived": item.get("archived", False),
        "isFork": item.get("fork", False),
    }


def search_repos(query: str, limit: int, sort: str,
                 pause: float = 0) -> tuple[list[dict], str | None]:
    """Run one repository search, following result pages up to ``limit``.

    Returns ``(results, error)`` where ``error`` is ``None`` on success or a
    short message describing why the search failed; pages fetched before a
    failure are still returned. ``pause`` is the delay between pages.
    """
    per_page = min(limit, 100)
    params = {"q": query, "order": "desc", "per_page": str(per_page)}
    sort_value = SORT_PARAM.get(sort, "stars")
    if sort_value:
        params["sort"] = sort_value
    results: list[dict] = []
    incomplete = False
    page = 1
    while True:
        try:
            data = api_get("/search/repositories", {**params, "page": str(page)})
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("message", "")
            except Exception:
                pass
            return results, f"query failed ({query!r}): HTTP {exc.code} {detail}".strip()
        except FETCH_ERRORS as exc:
            return results, f"query failed ({query!r}): {getattr(exc, 'reason', exc)}"
        items = data.get("items", []) if isinstance(data, dict) else []
        results += [normalize_item(it) for it in items]
        # GitHub answers 200 with this flag when a search times out part-way.
        incomplete |= isinstance(data, dict) and bool(data.get("incomplete_results"))
        if len(results) >= limit or len(items) < per_page:
            error = f"incomplete results from GitHub ({query!r})" if incomplete else None
            return results[:limit], error
        page += 1
        time.sleep(pause)


def detect_repo() -> str | None:
    """Best-effort ``owner/repo`` for the current checkout."""
    env = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in env:
        return env.strip()
    try:
        url = subprocess.run(
            ["git", "config", "--get", "remote.origin.url"],
            capture_output=True, text=True, check=True, timeout=15,
        ).stdout.strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return None
    # Cloud sessions may clone through a proxy, so don't rely on the host name.
    match = re.search(r"[:/]([^/:\s]+/[^/:\s]+?)(?:\.git)?/?$", url)
    return match.group(1) if match else None


def open_pr_repos(repo: str | None) -> tuple[set[str], list[str]]:
    """``owner/repo`` links already proposed (added) in any open pull request.

    Scanning open PRs prevents re-suggesting a project whose adding PR has not
    been merged yet — without this, every run until merge would stack a
    duplicate PR for the same find.

    Also returns an error for each check that failed. The links found by the
    other checks are kept.
    """
    if not repo:
        return set(), ["could not check open PRs: this checkout's GitHub repository "
                       "is unknown"]
    try:
        pulls = api_get(f"/repos/{repo}/pulls", {"state": "open", "per_page": "100"})
    except FETCH_ERRORS as exc:
        return set(), [f"could not list open PRs: {exc}"]
    if not isinstance(pulls, list):
        return set(), ["could not list open PRs: unexpected response"]

    found: set[str] = set()
    errors: list[str] = []
    for pr in pulls:
        number = pr.get("number")
        if number is None:
            continue
        try:
            files = api_get(f"/repos/{repo}/pulls/{number}/files", {"per_page": "100"})
        except FETCH_ERRORS as exc:
            errors.append(f"could not read the files of open PR #{number}: {exc}")
            continue
        if not isinstance(files, list):
            errors.append(f"could not read the files of open PR #{number}: "
                          "unexpected response")
            continue
        for f in files:
            found |= repos_in_text(f.get("patch") or "", plus_only=True)
    return found, errors


def parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        # GitHub returns RFC3339 timestamps, e.g. "2025-12-10T08:30:00Z".
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def discover(args: argparse.Namespace) -> tuple[list[dict], list[str]]:
    keywords = load_keywords(args.keywords)
    already = known_repos(args.root)
    errors: list[str] = []
    if args.exclude_open_prs:
        proposed, errors = open_pr_repos(detect_repo())
        already |= proposed
        for error in errors:
            print(f"  warning: {error}", file=sys.stderr)
    cutoff = datetime.now(timezone.utc) - timedelta(days=30 * args.inactive_months)

    # Filter in the search itself, so that repos we would drop anyway don't use
    # up the result limit and hide the ones we want.
    filters = f"stars:>={args.min_stars} pushed:>={cutoff.date()}"
    if args.no_archived:
        filters += " archived:false"

    candidates: dict[str, dict] = {}
    for i, query in enumerate(keywords):
        if not args.quiet:
            print(f"searching: {query}", file=sys.stderr)
        if i:
            time.sleep(args.sleep)  # stay under the search-API rate limit
        results, error = search_repos(f"{query} {filters}", args.limit,
                                      args.sort, args.sleep)
        if error:
            errors.append(error)
            print(f"  warning: {error}", file=sys.stderr)
        for repo in results:
            key = normalize_repo(repo.get("fullName", ""))
            if not key or "/" not in key:
                continue
            if key in already or key in candidates:
                continue
            if args.no_archived and repo.get("isArchived"):
                continue
            if args.no_forks and repo.get("isFork"):
                continue
            if (repo.get("stargazersCount") or 0) < args.min_stars:
                continue
            pushed = parse_ts(repo.get("pushedAt") or repo.get("updatedAt") or "")
            if pushed and pushed < cutoff:
                continue
            repo["_matchedQuery"] = query
            candidates[key] = repo

    results = sorted(candidates.values(),
                     key=lambda r: r.get("stargazersCount") or 0, reverse=True)
    return results, errors


def render_markdown(results: list[dict], errors: list[str]) -> str:
    lines: list[str] = []
    if errors:
        lines += [
            f"> ⚠️ {len(errors)} request(s) failed (possible rate limiting); "
            "results may be incomplete or already proposed in an open PR.",
            "",
        ]
    if not results:
        lines.append("No new candidate projects found.")
        return "\n".join(lines)
    lines += [
        f"## Candidate Catholic projects ({len(results)} found)",
        "",
        "Review each below; check off the ones worth adding to the list.",
        "",
    ]
    for r in results:
        stars = r.get("stargazersCount") or 0
        lang = r.get("language") or "—"
        desc = (r.get("description") or "").strip() or "_(no description)_"
        pushed = (r.get("pushedAt") or r.get("updatedAt") or "")[:10]
        lines.append(
            f"- [ ] [{r['fullName']}]({r['url']}) — ⭐ {stars} · {lang} · "
            f"pushed {pushed} · matched `{r['_matchedQuery']}`\n"
            f"      {desc}"
        )
    return "\n".join(lines)


def result_limit(value: str) -> int:
    """argparse type for --limit; GitHub returns at most 1000 search results."""
    limit = int(value)
    if not 1 <= limit <= 1000:
        raise argparse.ArgumentTypeError("must be between 1 and 1000")
    return limit


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=REPO_ROOT,
                        help="directory holding the list files (default: the repository)")
    parser.add_argument("--keywords", type=Path, default=DEFAULT_KEYWORDS,
                        help="path to the keywords file")
    parser.add_argument("--limit", type=result_limit, default=500,
                        help="max matching results per query, 1-1000 (default: 500)")
    parser.add_argument("--sort", choices=list(SORT_PARAM), default="stars",
                        help="how results are ranked per query (default: stars)")
    parser.add_argument("--min-stars", type=int, default=2,
                        help="minimum stars to include (default: 2)")
    parser.add_argument("--inactive-months", type=int, default=24,
                        help="drop repos not pushed within this many months (default: 24)")
    parser.add_argument("--sleep", type=float, default=DEFAULT_SLEEP,
                        help=f"seconds to pause between searches (default: {DEFAULT_SLEEP})")
    parser.add_argument("--no-archived", action=argparse.BooleanOptionalAction,
                        default=True, help="exclude archived repos (default: on)")
    parser.add_argument("--no-forks", action=argparse.BooleanOptionalAction,
                        default=True, help="exclude forks (default: on)")
    parser.add_argument("--exclude-open-prs", action=argparse.BooleanOptionalAction,
                        default=True,
                        help="also skip repos already proposed in open PRs (default: on)")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown",
                        help="output format (default: markdown)")
    parser.add_argument("--quiet", action="store_true",
                        help="suppress progress output on stderr")
    args = parser.parse_args()

    lists.load(args.root)   # exits with a clear error if a list file is missing
    if not args.keywords.exists():
        sys.exit(f"error: keywords file not found at {args.keywords}")

    ensure_auth()

    results, errors = discover(args)

    if args.format == "json":
        print(json.dumps(results, indent=2))
    else:
        print(render_markdown(results, errors))

    # Signal a degraded run so callers (e.g. the scheduled agent) don't mistake
    # a rate-limited sweep for "nothing new."
    if errors:
        print(f"warning: {len(errors)} request(s) failed; results may be "
              "incomplete or already proposed in an open PR.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
