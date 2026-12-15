#!/usr/bin/env python3
"""Audit the awesome-catholic list for staleness, in both directions.

For every entry it checks the backing GitHub/Codeberg repo's last push date
(via the REST APIs, token from GH_TOKEN/GITHUB_TOKEN) and proposes:

  - active section -> Attic   when a repo is archived or hasn't been pushed
                              in `--months` months (default 36);
  - Attic -> origin section   when an attic'd repo has become active again.

To make revival deterministic, entries moved to the Attic carry an
``<!-- origin: <Section> -->`` marker recording where they came from.

Website / app-store entries are *never* moved automatically (liveness checks
are too prone to false negatives from bot-blocking and sandboxed networks).
With ``--check-sites`` their links, including links inside descriptions, are
probed and reported for human review only:

  - up                    any 2xx/3xx answer;
  - up, incomplete chain  the server omits its intermediate certificate, but
                          the chain verifies once that is fetched from the
                          certificate's own download link, as browsers do;
  - works only at <url>   the listed URL fails but http:// or www. works;
  - not found             404/410: worth a look, the page may have moved;
  - blocked / error       other HTTP errors (e.g. 403, 999): check in a browser;
  - unreachable           no HTTP answer at all: check by hand.

Usage:
    ./scripts/audit.py                  # report proposed moves (no changes)
    ./scripts/audit.py --apply          # perform the repo moves in README.md
    ./scripts/audit.py --check-sites    # also report on website links
    ./scripts/audit.py --months 24 --format json

Exit codes: 0 ok; 1 fatal (no token / missing file); 2 some repo checks
failed. Site-check results never affect the exit code.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_README = REPO_ROOT / "README.md"

IMG = re.compile(r"!\[[^\]]*\]\([^)]*\)")
LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
GH = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
CB = re.compile(r"codeberg\.org/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", re.I)
ORIGIN = re.compile(r"\s*<!--\s*origin:\s*(.+?)\s*-->\s*$")

ATTIC = "Attic"
# Sections whose entries are never auto-moved into the Attic by age.
EXCLUDE = {"Contents", ATTIC, "Christian and Faith-Related", "Catholic-adjacent"}


@functools.lru_cache(maxsize=1)
def token():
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


def api_get(url):
    req = urllib.request.Request(url)
    req.add_header("User-Agent", "awesome-catholic-audit")
    req.add_header("Accept", "application/vnd.github+json")
    if token() and "api.github.com" in url:
        req.add_header("Authorization", f"Bearer {token()}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def primary(line):
    """Return (identifier, name, url) for the entry's main link, badges stripped."""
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


def repo_status(ident):
    """Return (pushed: datetime|None, archived: bool, ok: bool)."""
    host, repo = ident.split(":", 1)
    try:
        if host == "gh":
            d = api_get(f"https://api.github.com/repos/{repo}")
        else:
            d = api_get(f"https://codeberg.org/api/v1/repos/{repo}")
    except Exception:
        return None, False, False
    ts = d.get("pushed_at") or d.get("updated_at") or ""
    try:
        pushed = datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None
    except ValueError:
        pushed = None
    return pushed, bool(d.get("archived")), True


def read_origin(line):
    m = ORIGIN.search(line)
    return m.group(1) if m else None


def strip_origin(line):
    return ORIGIN.sub("", line).rstrip()


def add_origin(line, section):
    return f"{strip_origin(line)} <!-- origin: {section} -->"


def detect(lines, months, revive_months):
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(days=int(months * 30.44))
    revive_cutoff = now - timedelta(days=int(revive_months * 30.44))
    section = None
    to_attic, revive, flags, errors, sites = {}, {}, [], 0, 0
    for line in lines:
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if not line.startswith("- "):
            continue
        ident, name, _ = primary(line)
        if not ident:
            continue
        if ident.startswith("url:"):
            # Websites/apps are not auto-checked: link reachability from the
            # run environment is unreliable (sandboxed DNS/network), so it must
            # not drive classification. They are curated by hand; we only count
            # them here so they're acknowledged, not silently ignored.
            sites += 1
            continue
        pushed, archived, ok = repo_status(ident)
        if not ok:
            errors += 1
            continue
        stale = archived or (pushed is not None and pushed < stale_cutoff)
        if section == ATTIC:
            # Hysteresis: only revive on genuine recent activity, not merely
            # being under the staleness line — avoids boundary flapping.
            if not archived and pushed is not None and pushed >= revive_cutoff:
                origin = read_origin(line)
                if origin:
                    revive[ident] = (origin, name, pushed)
                else:
                    flags.append(f"{name}: revivable but has no origin tag")
        elif section not in EXCLUDE:
            if stale:
                to_attic[ident] = (section, name,
                                   "archived" if archived else
                                   (pushed.date().isoformat() if pushed else "?"))
    return to_attic, revive, flags, errors, sites


# --------------------------------------------------------------------------
# Website link check (report only, never drives a move)
# --------------------------------------------------------------------------

SITE_UA = ("Mozilla/5.0 (compatible; awesome-catholic-linkcheck; "
           "+https://github.com/CatholicOS/awesome-catholic)")
# The authorityInfoAccess "CA Issuers" access method (1.3.6.1.5.5.7.48.2),
# followed by a GeneralName URI ([6] IA5String): the intermediate's download link.
CA_ISSUERS = re.compile(rb"\x06\x08\x2b\x06\x01\x05\x05\x07\x30\x02\x86(.)", re.S)
REPO_HOSTS = ("github.com", "www.github.com", "codeberg.org")

_extra_cas = []          # intermediates fetched so far (DER bytes or PEM str)
_extra_lock = threading.Lock()


def site_links(lines):
    """Every non-repo http(s) link in a list entry, with its entry name and
    section: the main link and any link inside the description."""
    out, seen, section = [], set(), None
    for line in lines:
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if not line.startswith("- ") or section == "Contents":
            continue
        _, name, _ = primary(line)
        for m in LINK.finditer(IMG.sub("", line[2:])):
            url = m.group(2).split()[0]          # drop a "title" if present
            host = (urlsplit(url).hostname or "").lower()
            if host in REPO_HOSTS or url in seen:
                continue
            seen.add(url)
            out.append((section, name, url))
    return out


def _context():
    ctx = ssl.create_default_context()
    with _extra_lock:
        for ca in _extra_cas:
            ctx.load_verify_locations(cadata=ca)
    return ctx


def _get(url, ctx, timeout=20):
    """GET ``url``; return the final HTTP status (raises on no HTTP answer)."""
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
    req = urllib.request.Request(url, headers={"User-Agent": SITE_UA})
    try:
        with opener.open(req, timeout=timeout) as r:
            r.read(1024)
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _issuer_url(der):
    """The "CA Issuers" download link inside a DER certificate, or None."""
    m = CA_ISSUERS.search(der or b"")
    if not m:
        return None
    n = der[m.start(1)]
    if n & 0x80:                                 # URLs are short; be safe
        return None
    url = der[m.end():m.end() + n].decode("ascii", "replace")
    return url if url.startswith("http") else None


def _fetch_intermediate(host, port=443, depth=4):
    """Fetch the issuing certificates a server failed to send, following each
    certificate's own "CA Issuers" link upward (up to ``depth`` levels), as
    browsers do. Trust still has to end at a root already in the system
    store: the fetched certificates are only extra links in the chain.

    The unverified connection below only reads the server's certificate to
    find the first download link; nothing received on it is trusted, and the
    retried request in check_site() is fully verified."""
    nv = ssl.create_default_context()
    nv.check_hostname = False
    nv.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=15) as s:
        with nv.wrap_socket(s, server_hostname=host) as t:
            der = t.getpeercert(binary_form=True)
    fetched = []
    for _ in range(depth):
        url = _issuer_url(der)
        if not url:
            break
        req = urllib.request.Request(url, headers={"User-Agent": SITE_UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
        if data.lstrip().startswith(b"-----BEGIN"):
            der = ssl.PEM_cert_to_DER_cert(data.decode("ascii"))
        else:
            der = data
        try:
            ssl.create_default_context().load_verify_locations(cadata=der)
        except ssl.SSLError:                     # e.g. a PKCS#7 bundle
            break
        fetched.append(der)
    with _extra_lock:
        _extra_cas.extend(fetched)
    return bool(fetched)


def _verify_failed(err):
    reason = getattr(err, "reason", err)
    return isinstance(reason, ssl.SSLCertVerificationError) and \
        reason.verify_code in (2, 20)            # unable to get (local) issuer


def _variants(url):
    """http:// and www. alternatives for a URL that gets no answer."""
    p = urlsplit(url)
    host = p.hostname or ""
    hosts = [host] + ([] if host.startswith("www.") else ["www." + host])
    out = []
    for scheme in ("https", "http"):
        for h in hosts:
            alt = urlunsplit((scheme, h, p.path, p.query, p.fragment))
            if alt != url:
                out.append(alt)
    return out


def check_site(url):
    """Return (state, detail) for one link; see the module docstring."""
    def answer(status, state="up"):
        if status < 400:
            return state, str(status)
        if status in (404, 410):
            return "not found", str(status)
        return "blocked / error", str(status)

    try:
        return answer(_get(url, _context()))
    except Exception as e:                       # noqa: BLE001 - report all
        err = e
    if _verify_failed(err):
        try:
            if _fetch_intermediate(urlsplit(url).hostname):
                return answer(_get(url, _context()), "up, incomplete chain")
        except Exception:                        # noqa: BLE001
            pass
        return "unreachable", "TLS: incomplete certificate chain, not recoverable"
    reason = getattr(err, "reason", err)
    if isinstance(reason, ssl.SSLError):
        # Any other certificate/TLS problem (expired, wrong host...) is
        # reported as is: never suggest downgrading the link to http://.
        return "unreachable", f"TLS: {getattr(reason, 'verify_message', None) or reason}"[:120]
    for alt in _variants(url):
        try:
            state, detail = answer(_get(alt, _context()))
        except Exception:                        # noqa: BLE001
            continue
        if state == "up":
            return f"works only at {alt}", detail
    return "unreachable", str(reason)[:120]


def check_sites(lines, workers=8):
    links = site_links(lines)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda t: check_site(t[2]), links))
    return [{"section": s, "name": n, "url": u, "state": st, "detail": d}
            for (s, n, u), (st, d) in zip(links, results)]


def section_end(lines, section):
    """Index just past the last content line of ``section`` (insertion point)."""
    start = next((i for i, row in enumerate(lines)
                  if row.startswith("## ") and row[3:].strip() == section), None)
    if start is None:
        return None
    i = start + 1
    last = start
    while i < len(lines) and not lines[i].startswith("## "):
        if lines[i].strip():
            last = i
        i += 1
    return last + 1


def apply_moves(lines, to_attic, revive):
    moved_attic, moved_back = [], {}
    kept = []
    section = None
    for line in lines:
        if line.startswith("## "):
            section = line[3:].strip()
            kept.append(line)
            continue
        if line.startswith("- "):
            ident, _, _ = primary(line)
            if section != ATTIC and ident in to_attic:
                moved_attic.append(add_origin(line, section))
                continue
            if section == ATTIC and ident in revive:
                origin = revive[ident][0]
                moved_back.setdefault(origin, []).append(strip_origin(line))
                continue
        kept.append(line)

    lines = kept
    # Revive first (sections still intact), then append to Attic.
    for origin, entries in moved_back.items():
        idx = section_end(lines, origin)
        if idx is not None:
            lines[idx:idx] = entries
    idx = section_end(lines, ATTIC)
    if idx is not None:
        lines[idx:idx] = moved_attic
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--readme", type=Path, default=DEFAULT_README)
    ap.add_argument("--months", type=float, default=36,
                    help="inactivity months before an active entry is attic'd (default: 36)")
    ap.add_argument("--revive-months", type=float, default=12,
                    help="recent-activity months for an attic entry to be revived (default: 12)")
    ap.add_argument("--apply", action="store_true",
                    help="perform the repo moves in README.md")
    ap.add_argument("--check-sites", action="store_true",
                    help="also probe website/app links and report them (never moves anything)")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    args = ap.parse_args()

    if not args.readme.exists():
        sys.exit(f"error: README not found at {args.readme}")
    _proxy = any(os.environ.get(k) == "proxy-injected" for k in ("GH_TOKEN", "GITHUB_TOKEN"))
    if not token() and not _proxy:
        sys.exit("error: set GH_TOKEN or GITHUB_TOKEN (GitHub API requires auth).")

    lines = args.readme.read_text(encoding="utf-8").split("\n")
    to_attic, revive, flags, errors, sites = detect(
        lines, args.months, args.revive_months)
    site_results = check_sites(lines) if args.check_sites else None

    if args.format == "json":
        out = {
            "to_attic": {k: {"from": v[0], "name": v[1], "last": v[2]}
                         for k, v in to_attic.items()},
            "revive": {k: {"to": v[0], "name": v[1]} for k, v in revive.items()},
            "flags": flags, "check_errors": errors,
        }
        if site_results is None:
            out["sites_unchecked"] = sites
        else:
            out["sites"] = site_results
        print(json.dumps(out, indent=2))
    else:
        print(f"## Stale -> Attic ({len(to_attic)})")
        for sec, name, last in to_attic.values():
            print(f"  - {name} [{sec}] last activity {last}")
        print(f"\n## Attic -> active ({len(revive)})")
        for sec, name, pushed in revive.values():
            print(f"  - {name} -> {sec} (pushed {pushed.date()})")
        if flags:
            print(f"\n## Flagged for manual review ({len(flags)})")
            for f in flags:
                print(f"  - {f}")
        if site_results is None:
            print(f"\n{sites} website/app entries not auto-checked "
                  "(use --check-sites, or curate by hand).")
        else:
            review = [r for r in site_results if r["state"] != "up"]
            print(f"\n## Website links (report only; {len(site_results)} checked, "
                  f"{len(site_results) - len(review)} up)")
            for r in review:
                print(f"  - {r['name']} [{r['section']}] {r['url']}: "
                      f"{r['state']} ({r['detail']})")
        if errors:
            print(f"{errors} repo check(s) failed.")

    if args.apply:
        new = apply_moves(lines, to_attic, revive)
        args.readme.write_text("\n".join(new), encoding="utf-8")
        print(f"\napplied: {len(to_attic)} -> Attic, {len(revive)} revived.",
              file=sys.stderr)

    sys.exit(2 if errors else 0)


if __name__ == "__main__":
    main()
