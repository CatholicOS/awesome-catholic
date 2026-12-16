#!/usr/bin/env python3
"""Re-badge and re-order the awesome-catholic list by star count.

Works on all four list files (README.md, EMERGING.md, WEBSITES.md, ATTIC.md).
Adds a live star badge to every code-repo entry (after its language badge, if
any) and sorts each section by stars descending, placing non-repo
(website/app) entries after the repos. Idempotent — re-running only refreshes
the ordering as star counts change and badges any newly-added repos.

Token resolution (for the star counts): GH_TOKEN / GITHUB_TOKEN, then the gh
CLI, then git's credential helper.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import lists
from lists import ATTIC, CB, GH, IMG, LINK, SECTIONS, api_get, token  # noqa: F401

REPO_ROOT = lists.REPO_ROOT
# leading "- " + an optional single image badge (the language badge)
HEAD = re.compile(r"^(- )(!\[[^\]]*\]\([^)]*\) )?(.*)$", re.S)


def repo_of(line):
    """(host, owner, repo) of the entry's main link, original case, or None."""
    m = LINK.search(IMG.sub("", line[2:]))
    if not m:
        return None
    for host, rx in (("gh", GH), ("cb", CB)):
        r = rx.search(m.group(2))
        if r:
            owner, repo = r.group(1).split("/", 1)
            return host, owner, repo.removesuffix(".git")
    return None


_stars = {}
def stars(host, owner, repo):
    """Current star count, or None if the lookup failed — kept distinct from a
    real 0 so a network/rate-limit error can't silently re-order a repo."""
    key = (host, owner.lower(), repo.lower())
    if key in _stars:
        return _stars[key]
    try:
        if host == "gh":
            n = api_get(f"https://api.github.com/repos/{owner}/{repo}").get("stargazers_count", 0)
        else:
            n = api_get(f"https://codeberg.org/api/v1/repos/{owner}/{repo}").get("stars_count", 0)
    except Exception:
        n = None
    _stars[key] = n
    return n


# shields.io treats a trailing .svg/.json/.png/... in the path as a format
# extension, which breaks the live github/stars badge for repos whose name ends
# that way (e.g. "summa.json"). Those fall back to a static count badge instead.
BAD_EXT = (".svg", ".json", ".png", ".jpg", ".jpeg", ".gif")
STAR = re.compile(r"!\[⭐\]\([^)]*\)\s*")
LANG = re.compile(r"(!\[[^\]]*\]\([^)]*\) )(.*)$", re.S)


def star_badge(host, owner, repo, count):
    if repo.lower().endswith(BAD_EXT):
        n = count if count is not None else 0
        return f"![⭐](https://img.shields.io/badge/%E2%AD%90-{n}-blue)"
    if host == "gh":
        url = f"https://img.shields.io/github/stars/{owner}/{repo}?label=%E2%AD%90"
    else:
        url = (f"https://img.shields.io/gitea/stars/{owner}/{repo}"
               "?gitea_url=https%3A%2F%2Fcodeberg.org&label=%E2%AD%90")
    return f"![⭐]({url})"


def add_badge(line, host, owner, repo, count):
    """(Re)build the star badge: strip any existing one, then insert a fresh
    badge after the language badge (if any). Regenerating keeps static counts
    current and is a no-op for dynamic badges."""
    body = STAR.sub("", line[2:])
    star = star_badge(host, owner, repo, count)
    m = LANG.match(body)
    if m:
        return f"- {m.group(1)}{star} {m.group(2)}"
    return f"- {star} {body}"


def sort_lines(lines, stars):
    """Re-badge and sort every list section. ``stars(ident)`` returns the
    star count or None when the lookup failed. Returns (new lines, badges
    added, idents whose lookup failed). Text outside list sections is kept."""
    out, i, n_badged, failed = [], 0, 0, []
    while i < len(lines):
        line = lines[i]
        name = line[3:].strip() if line.startswith("## ") else None
        if name is None or not (name in SECTIONS or name == ATTIC):
            out.append(line)
            i += 1
            continue
        j = i + 1
        while j < len(lines) and not lines[j].startswith("## "):
            j += 1
        body = lines[i + 1:j]
        k = 0
        preamble = []
        while k < len(body) and not body[k].startswith("- "):
            preamble.append(body[k])
            k += 1
        while preamble and not preamble[0].strip():
            preamble.pop(0)
        while preamble and not preamble[-1].strip():
            preamble.pop()
        items = []
        while k < len(body):
            if body[k].startswith("- "):
                item = [body[k]]
                k += 1
                while k < len(body) and body[k].strip() and not body[k].startswith("- "):
                    item.append(body[k])
                    k += 1
                items.append(item)
            else:
                k += 1
        decorated = []
        for idx, item in enumerate(items):
            r = repo_of(item[0])
            if r:
                s_ = stars(f"{r[0]}:{r[1]}/{r[2]}")
                if s_ is None:
                    failed.append(f"{r[1]}/{r[2]}")
                badged = add_badge(item[0], *r, s_)
                if badged != item[0]:
                    n_badged += 1
                item[0] = badged
                key = (0, -(s_ or 0), idx)   # repos first, stars desc
            else:
                key = (1, 0, idx)            # non-repo entries after, stable
            decorated.append((key, item))
        decorated.sort(key=lambda d: d[0])
        out += [line, ""]
        if preamble:
            out += preamble + [""]
        for _, item in decorated:
            out.extend(item)
        out.append("")
        i = j
    return out, n_badged, failed


def _stars_by_ident(ident):
    host, rest = ident.split(":", 1)
    owner, repo = rest.split("/", 1)
    return stars(host, owner, repo)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=REPO_ROOT,
                    help="directory holding the list files (default: the repository)")
    args = ap.parse_args()

    docs = lists.load(args.root)
    new, n_badged, failed = {}, 0, []
    for name, lines in docs.items():
        new[name], n, f = sort_lines(lines, _stars_by_ident)
        n_badged += n
        failed += f
    if failed:
        sys.exit(f"error: star lookup failed for {len(failed)} repo(s) "
                 f"({', '.join(failed[:5])}{'…' if len(failed) > 5 else ''}); "
                 "aborting without re-sorting to avoid mis-ordering.")
    for name, lines in new.items():
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).rstrip() + "\n"
        new[name] = text.split("\n")
    lists.save(new, args.root)
    print(f"re-sorted {len(new)} files; added {n_badged} new star badge(s)")


if __name__ == "__main__":
    main()
