"""Shared helpers for the four list files (README, EMERGING, WEBSITES, ATTIC).

Owns the file set, entry parsing, section handling and entry moves. The other
scripts use it so they all agree on what an entry is and where it lives.
Standard library only.
"""

from __future__ import annotations

import functools
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parent.parent

README, EMERGING, WEBSITES, ATTIC_FILE = (
    "README.md", "EMERGING.md", "WEBSITES.md", "ATTIC.md")
LIST_FILES = (README, EMERGING, WEBSITES, ATTIC_FILE)
ATTIC = "Attic"
STAR_THRESHOLD = 3

SECTIONS: tuple[str, ...] = (
    "APIs", "Apps", "Mobile-Apps", "Web-Apps", "AI Tools", "Websites",
    "Command Line", "Data", "Hardware", "Related-Awesome-Lists",
    "Catholic-adjacent", "Christian and Faith-Related",
)
# Sections that hold text rather than entries. Any other section is a list, even
# one missing from SECTIONS, so that a section added by hand isn't skipped.
NOTE_SECTIONS = ("What We Include", "Contents", "Credits")
SECTION_INTROS: dict[str, str] = {
    "Catholic-adjacent": (
        "Tools that are not specifically Catholic (nor broadly Christian/faith) "
        "but are commonly relied on in Catholic work — chiefly ecclesiastical "
        "Latin."),
    "Christian and Faith-Related": (
        "Projects that are Christian or broadly faith-related but not "
        "specifically Catholic. Kept here for reference."),
}

Docs = dict[str, list[str]]

IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
# [name](url "optional title"). The URL may contain balanced parentheses, e.g.
# .../wiki/Church_(building); a quoted title may contain any.
LINK = re.compile(
    r"\[([^\]]+)\]\(\s*(https?://(?:[^()\s]|\([^()\s]*\))+)"
    r"""(?:\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\([^()]*\)))?\s*\)""")
GH = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
CB = re.compile(r"codeberg\.org/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)


class Entry(NamedTuple):
    section: str
    start: int            # index of the "- " line
    lines: list[str]      # the bullet and its continuation lines


# ---------------------------------------------------------------- files

def load(root: Path = REPO_ROOT) -> Docs:
    docs: Docs = {}
    for name in LIST_FILES:
        p = Path(root) / name
        if not p.is_file():
            raise SystemExit(f"error: missing list file {name} (looked in {root})")
        docs[name] = p.read_text(encoding="utf-8").split("\n")
    return docs


def save(docs: Docs, root: Path = REPO_ROOT) -> None:
    """Write every file in full under a temporary name before replacing any, so
    a failed write can't leave half of a move behind."""
    temps = {Path(root) / name: Path(root) / f".{name}.tmp" for name in docs}
    try:
        for temp, lines in zip(temps.values(), docs.values()):
            temp.write_text("\n".join(lines), encoding="utf-8")
        for path, temp in temps.items():
            os.replace(temp, path)
    finally:
        for temp in temps.values():
            temp.unlink(missing_ok=True)


# ------------------------------------------------------------- parsing

def _headings(lines: list[str]) -> list[tuple[int, str]]:
    return [(i, l[3:].strip()) for i, l in enumerate(lines) if l.startswith("## ")]


def _section_range(lines: list[str], section: str) -> tuple[int, int] | None:
    """(heading index, end index) of a section; end is the next heading."""
    hs = _headings(lines)
    for k, (i, name) in enumerate(hs):
        if name == section:
            return i, (hs[k + 1][0] if k + 1 < len(hs) else len(lines))
    return None


def is_entry_section(name: str) -> bool:
    return name not in NOTE_SECTIONS


def entries(lines: list[str]) -> list[Entry]:
    """All list entries. Skips NOTE_SECTIONS and text before the first "## "."""
    out: list[Entry] = []
    section = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            section = line[3:].strip()
        elif section and is_entry_section(section) and line.startswith("- "):
            j = i + 1
            while j < len(lines) and not re.match(r"- |#{1,6} ", lines[j]):
                # A blank line ends the entry, unless an indented paragraph
                # follows: in Markdown that still belongs to the bullet.
                if not lines[j].strip() and not (
                        j + 1 < len(lines) and lines[j + 1].startswith(("  ", "\t"))
                        and lines[j + 1].strip()):
                    break
                j += 1
            out.append(Entry(section, i, lines[i:j]))
            i = j
            continue
        i += 1
    return out


def primary(line: str) -> tuple[str | None, str | None, str | None]:
    """(identifier, name, url) of the entry's main link, badges stripped."""
    m = LINK.search(IMG.sub("", line[2:]))
    if not m:
        return None, None, None
    name, url = m.group(1), m.group(2)
    g, c = GH.search(url), CB.search(url)
    if g:
        return "gh:" + g.group(1).removesuffix(".git").lower(), name, url
    if c:
        return "cb:" + c.group(1).removesuffix(".git").lower(), name, url
    return "url:" + url.lower().rstrip("/"), name, url


# --------------------------------------------------------------- moves

def remove_entry(lines: list[str], start: int) -> tuple[list[str], list[str]]:
    """(new lines, the removed entry's lines) for the entry at index ``start``
    (see Entry), which tells apart two copies of one project. KeyError if no
    entry starts there."""
    for e in entries(lines):
        if e.start == start:
            return lines[:start] + lines[start + len(e.lines):], list(e.lines)
    raise KeyError(start)


def _label(section: str) -> str:
    # Only our own names use a hyphen for a space ("Mobile-Apps").
    if section in SECTIONS and section not in SECTION_INTROS:
        return section.replace("-", " ")
    return section


def _anchor(section: str) -> str:
    """The anchor GitHub gives a heading: punctuation goes, then each space
    becomes a hyphen ("Q & A" -> "q--a")."""
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", section.strip().lower()))


def _contents_line(section: str) -> str:
    return f"- [{_label(section)}](#{_anchor(section)})"


def _contents_bounds(lines: list[str]) -> tuple[int, int] | None:
    return _section_range(lines, "Contents")


def _contents_index(lines: list[str], section: str) -> int | None:
    r = _contents_bounds(lines)
    if not r:
        return None
    for i in range(r[0], r[1]):
        if lines[i].rstrip().endswith(f"](#{_anchor(section)})"):
            return i
    return None


def add_entry(lines: list[str], section: str, entry: list[str]) -> list[str]:
    """Append the entry to the end of its section, creating the section (and
    its Contents line and intro) if it doesn't exist: in SECTIONS order, or
    after the other sections if it isn't one of them."""
    lines = list(lines)
    r = _section_range(lines, section)
    if r:
        last = r[1] - 1
        while last > r[0] and not lines[last].strip():
            last -= 1
        lines[last + 1:last + 1] = entry
        return lines

    # New section: place it before the next section in order, else before the
    # Credits, else at the end.
    order = SECTIONS.index(section) if section in SECTIONS else None
    insert_at = None
    next_section = None
    if order is not None:
        for later in SECTIONS[order + 1:]:
            rr = _section_range(lines, later)
            if rr:
                insert_at, next_section = rr[0], later
                break
    if insert_at is None:
        insert_at = next((i for i, name in _headings(lines) if name == "Credits"), None)
    block = [f"## {section}", ""]
    if section in SECTION_INTROS:
        block += [SECTION_INTROS[section], ""]
    block += entry + [""]
    if insert_at is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += [""] + block[:-1] + [""]
    else:
        lines[insert_at:insert_at] = block

    # Contents line
    cr = _contents_bounds(lines)
    if cr and section != ATTIC:
        ci = _contents_index(lines, next_section or "Credits")
        if ci is None:
            listed = [i for i in range(cr[0], cr[1]) if lines[i].startswith("- [")]
            ci = listed[-1] + 1 if listed else None
        if ci is None:                  # the contents list is empty
            while cr[0] + 1 < len(lines) and not lines[cr[0] + 1].strip():
                del lines[cr[0] + 1]
            lines[cr[0] + 1:cr[0] + 1] = ["", _contents_line(section), ""]
            return lines
        lines.insert(ci, _contents_line(section))
    return lines


def drop_empty_sections(lines: list[str]) -> list[str]:
    """Remove list sections that have no entries and no text beyond their
    standard intro, together with their Contents lines."""
    lines = list(lines)
    for section in [name for _, name in _headings(lines)]:
        if section == ATTIC or not is_entry_section(section):
            continue
        r = _section_range(lines, section)
        if not r:
            continue
        body = [l.strip() for l in lines[r[0] + 1:r[1]] if l.strip()]
        intro = SECTION_INTROS.get(section)
        if any(l.startswith("- ") for l in body):
            continue
        if body and body != ([intro] if intro else []):
            continue
        del lines[r[0]:r[1]]
        ci = _contents_index(lines, section)
        if ci is not None:
            del lines[ci]
    return lines


# ----------------------------------------------------------------- API

@functools.lru_cache(maxsize=1)
def token() -> str | None:
    """A GitHub token from the environment, the gh CLI, or git's credential
    helper. Resolved once and cached."""
    env = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if env == "proxy-injected":
        return None  # proxy injects the real token; don't pass the sentinel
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


def api_get(url: str):
    req = urllib.request.Request(url)
    req.add_header("User-Agent", "awesome-catholic")
    req.add_header("Accept", "application/vnd.github+json")
    if token() and "api.github.com" in url:
        req.add_header("Authorization", f"Bearer {token()}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())
