#!/usr/bin/env python3
"""Audit the awesome-catholic list for staleness, in both directions.

For every entry it checks the backing GitHub/Codeberg repo's last push date
(via the REST APIs, token from GH_TOKEN/GITHUB_TOKEN) and proposes:

  - EMERGING.md -> README.md   when a repo reaches 3 stars (same section);
  - README.md / EMERGING.md -> ATTIC.md   when a repo is archived or hasn't
                              been pushed in `--months` months (default 36);
                              stale beats promotion, README never demotes
                              (repos in ``KEEP`` don't go stale by age);
  - ATTIC.md -> README.md or EMERGING.md   when an attic'd repo has become
                              active again (by its star count).

To make revival deterministic, entries moved to the Attic carry an
``<!-- origin: <Section> -->`` marker recording where they came from.

WEBSITES.md entries are *never* moved automatically (liveness checks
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
  - unreachable           no HTTP answer at all: check by hand;
  - not checked           the overall time limit ran out first.

Usage:
    ./scripts/audit.py                  # report proposed moves (no changes)
    ./scripts/audit.py --apply          # perform the repo moves
    ./scripts/audit.py --check-sites    # also report on website links
    ./scripts/audit.py --months 24 --format json

Exit codes: 0 ok; 1 fatal (no token / missing list file); 2 some repo checks
failed. Site-check results never affect the exit code.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import queue
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit, urlunsplit

import lists
from lists import (ATTIC, ATTIC_FILE, EMERGING, IMG, LINK, README, SECTIONS,
                   STAR_THRESHOLD, WEBSITES, api_get, token)

REPO_ROOT = lists.REPO_ROOT

ORIGIN = re.compile(r"\s*<!--\s*origin:\s*(.+?)\s*-->\s*$")

# Sections whose entries are never auto-moved into the Attic by age.
EXCLUDE = {"Christian and Faith-Related", "Catholic-adjacent"}

# Repos never moved into the Attic by age: finished works that need no updates.
# Lower-case identifiers, "gh:owner/repo" or "cb:owner/repo". An archived repo
# still moves.
KEEP = {
    "gh:fidalgobr/bibliaavemariajson",   # a complete Bible text in JSON
}


class Status(NamedTuple):
    stars: int
    pushed: datetime | None
    archived: bool


def repo_status(ident):
    """Status of a GitHub/Codeberg repo, or None when the lookup fails."""
    host, repo = ident.split(":", 1)
    try:
        if host == "gh":
            d = api_get(f"https://api.github.com/repos/{repo}")
            stars = d.get("stargazers_count")
        else:
            d = api_get(f"https://codeberg.org/api/v1/repos/{repo}")
            stars = d.get("stars_count")
    except Exception:
        return None
    ts = d.get("pushed_at") or d.get("updated_at") or ""
    try:
        pushed = datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None
    except ValueError:
        pushed = None
    return Status(int(stars or 0), pushed, bool(d.get("archived")))


def read_origin(line):
    m = ORIGIN.search(line)
    return m.group(1) if m else None


def strip_origin(line):
    return ORIGIN.sub("", line).rstrip()


def add_origin(line, section):
    return f"{strip_origin(line)} <!-- origin: {section} -->"


class Move(NamedTuple):
    ident: str
    name: str
    src: str              # file name
    dst: str              # file name
    section: str          # destination section, or the origin section for Attic moves
    detail: str           # "archived", a push date, or "N stars"
    start: int            # index of the entry's first line in src


class Plan(NamedTuple):
    moves: list
    flags: list
    errors: int
    sites: int


def plan_moves(docs, status, now, months=36, revive_months=12):
    stale_cutoff = now - timedelta(days=int(months * 30.44))
    revive_cutoff = now - timedelta(days=int(revive_months * 30.44))
    present = {f: {lists.primary(e.lines[0])[0] for e in lists.entries(docs[f])}
               for f in docs}
    moves, flags, errors, sites = [], [], 0, 0
    for f in (README, EMERGING, ATTIC_FILE, WEBSITES):
        for e in lists.entries(docs[f]):
            ident, name, _ = lists.primary(e.lines[0])
            if not ident:
                flags.append(f"entry without a recognisable link in {f}: {e.lines[0][:80]}")
                continue
            if f == WEBSITES:
                sites += 1          # never moved or looked up
                continue
            if ident.startswith("url:"):
                sites += 1
                flags.append(f"{name}: not a repository, belongs in {WEBSITES}")
                continue
            st = status(ident)
            if st is None:
                errors += 1
                continue
            stale = st.archived or (ident not in KEEP and st.pushed is not None
                                    and st.pushed < stale_cutoff)
            last = ("archived" if st.archived else
                    (st.pushed.date().isoformat() if st.pushed else "?"))
            if f == ATTIC_FILE:
                # Hysteresis: revive only on genuine recent activity.
                if st.archived or st.pushed is None or st.pushed < revive_cutoff:
                    continue
                origin = read_origin(e.lines[-1])
                if origin not in SECTIONS:
                    flags.append(f"{name}: revivable but its origin tag is "
                                 + ("missing" if origin is None else f"unknown ({origin})"))
                    continue
                dst = README if st.stars >= STAR_THRESHOLD else EMERGING
                if ident in present[dst]:
                    flags.append(f"{name}: revivable but already listed in {dst}")
                    continue
                moves.append(Move(ident, name, f, dst, origin, f"{st.stars} stars", e.start))
                present[dst].add(ident)
                continue
            if stale and e.section not in EXCLUDE:
                if ident in present[ATTIC_FILE]:
                    flags.append(f"{name}: stale but already listed in {ATTIC_FILE}")
                    continue
                moves.append(Move(ident, name, f, ATTIC_FILE, e.section, last, e.start))
                present[ATTIC_FILE].add(ident)
            elif f == EMERGING and st.stars >= STAR_THRESHOLD:
                if ident in present[README]:
                    flags.append(f"{name}: has {st.stars} stars but already listed in {README}")
                    continue
                moves.append(Move(ident, name, f, README, e.section, f"{st.stars} stars", e.start))
                present[README].add(ident)
    return Plan(moves, flags, errors, sites)


def apply_plan(docs, plan):
    new = {f: list(v) for f, v in docs.items()}
    changed = set()
    taken = {}
    # Take every entry out first, from the bottom up, so that the line numbers
    # in the plan stay right.
    for m in sorted(plan.moves, key=lambda m: m.start, reverse=True):
        new[m.src], taken[m] = lists.remove_entry(new[m.src], m.start)
    for m in plan.moves:
        entry = taken[m]
        if m.dst == ATTIC_FILE:
            entry[-1] = add_origin(entry[-1], m.section)
            section = ATTIC
        else:
            entry[-1] = strip_origin(entry[-1])
            section = m.section
        new[m.dst] = lists.add_entry(new[m.dst], section, entry)
        changed |= {m.src, m.dst}
    for f in changed:
        new[f] = lists.drop_empty_sections(new[f])
    return new


# --------------------------------------------------------------------------
# Website link check (report only, never drives a move)
# --------------------------------------------------------------------------

SITE_UA = ("Mozilla/5.0 (compatible; awesome-catholic-linkcheck; "
           "+https://github.com/CatholicOS/awesome-catholic)")
# The authorityInfoAccess "CA Issuers" access method (1.3.6.1.5.5.7.48.2),
# followed by a GeneralName URI ([6] IA5String): the intermediate's download link.
CA_ISSUERS = re.compile(rb"\x06\x08\x2b\x06\x01\x05\x05\x07\x30\x02\x86(.)", re.S)
REPO_HOSTS = ("github.com", "www.github.com", "codeberg.org")

MAX_CERT_BYTES = 64 * 1024     # real certificates are a few KB
SITES_DEADLINE = 180           # seconds allowed for the whole site check


def site_links(docs):
    """Every non-repo http(s) link in the list entries of every file, with its
    entry name and section: the main link and any link in the description."""
    out, seen = [], set()
    for f in lists.LIST_FILES:
        for e in lists.entries(docs[f]):
            _, name, _ = lists.primary(e.lines[0])
            for line in e.lines:
                body = IMG.sub("", line[2:] if line.startswith("- ") else line)
                for m in LINK.finditer(body):
                    url = m.group(2)
                    try:
                        host = (urlsplit(url).hostname or "").lower()
                    except ValueError:               # malformed: gets reported
                        host = ""
                    if host in REPO_HOSTS or url in seen:
                        continue
                    seen.add(url)
                    out.append((e.section, name, url))
    return out


def _context(intermediates=()):
    """A verifying context on the system trust store. ``intermediates`` only
    help to complete a chain: _intermediate() never lets a self-signed one
    in, and with partial chains off (Python 3.13+ turns them on) OpenSSL
    accepts nothing but a self-signed root as the end of a chain."""
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
    for der in intermediates:
        ctx.load_verify_locations(cadata=der)
    return ctx


class _Connection(http.client.HTTPSConnection):
    """Records which endpoint failed verification: after a redirect it is
    not necessarily the one in the listed URL."""

    def connect(self):
        try:
            super().connect()
        except ssl.SSLCertVerificationError as e:
            e.endpoint = (getattr(self, "_tunnel_host", None) or self.host,
                          getattr(self, "_tunnel_port", None) or self.port)
            raise


class _Handler(urllib.request.HTTPSHandler):
    def __init__(self, ctx):
        super().__init__(context=ctx)
        self._ctx = ctx

    def https_open(self, req):
        return self.do_open(_Connection, req, context=self._ctx)


class _Redirect(urllib.request.HTTPRedirectHandler):
    """Follows redirects without reading their bodies: the stock handler
    reads each one in full, however large."""

    def http_error_302(self, req, fp, code, msg, headers):
        fp.read = lambda *args: b""
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_302
    if hasattr(urllib.request.HTTPRedirectHandler, "http_error_308"):
        http_error_308 = http_error_302          # Python 3.11+


def _get(url, ctx, timeout=20):
    """GET ``url``; return the final HTTP status (raises on no HTTP answer)."""
    opener = urllib.request.build_opener(_Handler(ctx), _Redirect)
    req = urllib.request.Request(url, headers={"User-Agent": SITE_UA})
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status                      # the body doesn't matter
    except urllib.error.HTTPError as e:
        with e:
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
    return url if url.startswith(("http://", "https://")) else None


def _intermediate(data):
    """``data`` as DER if it is exactly one CA certificate that is not
    self-signed, else None. Loading a self-signed one would make it a
    trusted root, so a private root must never get through here."""
    try:
        if data.lstrip().startswith(b"-----BEGIN"):
            data = ssl.PEM_cert_to_DER_cert(data.decode("ascii").strip())
        probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)      # empty store
        probe.load_verify_locations(cadata=data)
        if probe.cert_store_stats() != {"x509": 1, "crl": 0, "x509_ca": 1}:
            return None
        cert = probe.get_ca_certs()[0]
    except (ssl.SSLError, ValueError):           # e.g. a PKCS#7 bundle
        return None

    def norm(name):                              # OpenSSL ignores case/spacing
        return [[(k, " ".join(v.split()).casefold()) for k, v in rdn]
                for rdn in name]
    return None if norm(cert["subject"]) == norm(cert["issuer"]) else data


def _fetch_intermediates(host, port, depth=4):
    """Fetch the issuing certificates a server failed to send, following each
    certificate's own "CA Issuers" link upward (up to ``depth`` levels), as
    browsers do. Returns whatever usable ones were found.

    The unverified connection below only reads the server's certificate to
    find the first download link; nothing received on it is trusted, and the
    retried request in _status() is fully verified."""
    nv = ssl.create_default_context()
    nv.check_hostname = False
    nv.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=15) as s:
        with nv.wrap_socket(s, server_hostname=host) as t:
            der = t.getpeercert(binary_form=True)
    opener = urllib.request.build_opener(_Redirect)
    found = []
    for _ in range(depth):
        url = _issuer_url(der)
        if not url:
            break
        try:
            req = urllib.request.Request(url, headers={"User-Agent": SITE_UA})
            with opener.open(req, timeout=15) as r:
                data = r.read(MAX_CERT_BYTES + 1)
        except (OSError, ValueError, http.client.HTTPException):
            break                                # keep what we already have
        der = _intermediate(data) if len(data) <= MAX_CERT_BYTES else None
        if der is None:
            break
        found.append(der)
    return found


def _verify_failed(err):
    reason = getattr(err, "reason", err)
    return isinstance(reason, ssl.SSLCertVerificationError) and \
        reason.verify_code in (2, 20)            # unable to get (local) issuer


def _variants(url):
    """http:// and www. alternatives for a URL that gets no answer."""
    p = urlsplit(url)
    host = p.hostname or ""
    if p.port:                                   # a port is scheme-specific
        return []
    hosts = [host] + ([] if host.startswith("www.") else ["www." + host])
    out = []
    for scheme in ("https", "http"):
        for h in hosts:
            alt = urlunsplit((scheme, h, p.path, p.query, p.fragment))
            if alt != url:
                out.append(alt)
    return out


def _status(url):
    """Return (HTTP status, whether an incomplete chain had to be completed)
    for ``url``; raises when there is no verified HTTP answer."""
    extra, tried = [], set()
    while True:
        try:
            return _get(url, _context(extra)), bool(extra)
        except Exception as e:                   # noqa: BLE001
            if not _verify_failed(e):
                raise
            # One recovery per endpoint: a redirect can lead to a second one.
            endpoint = getattr(getattr(e, "reason", e), "endpoint", None)
            found = []
            if endpoint and endpoint not in tried:
                tried.add(endpoint)
                try:
                    found = _fetch_intermediates(*endpoint)
                except Exception:                # noqa: BLE001
                    pass
            if not found:
                raise
            extra += found


def check_site(url, retry_after=2):
    """Return (state, detail) for one link; see the module docstring."""
    try:
        try:
            status, completed = _status(url)
        except Exception as e:                   # noqa: BLE001
            if isinstance(getattr(e, "reason", e), ssl.SSLError):
                raise
            time.sleep(retry_after)              # maybe a network blip
            status, completed = _status(url)
    except Exception as e:                       # noqa: BLE001 - report all
        err = e
    else:
        if status < 400:
            return "up, incomplete chain" if completed else "up", str(status)
        if status in (404, 410):
            return "not found", str(status)
        return "blocked / error", str(status)

    if _verify_failed(err):
        return "unreachable", "TLS: incomplete certificate chain, not recoverable"
    reason = getattr(err, "reason", err)
    if isinstance(reason, ssl.SSLError):
        # Any other certificate/TLS problem (expired, wrong host...) is
        # reported as is: never suggest downgrading the link to http://.
        return "unreachable", f"TLS: {getattr(reason, 'verify_message', None) or reason}"[:120]
    for alt in _variants(url):
        try:
            status, completed = _status(alt)
        except Exception:                        # noqa: BLE001
            continue
        if status < 400:
            return (f"works only at {alt}",
                    f"{status}, incomplete chain" if completed else str(status))
    return "unreachable", str(reason)[:120]


def check_sites(docs, workers=8, deadline=SITES_DEADLINE):
    """Check every site link. Links still unfinished after ``deadline``
    seconds are reported as such, so a stalling server can't hold up the
    audit (the workers are daemon threads and die with the process)."""
    links = site_links(docs)
    todo, done, results = queue.SimpleQueue(), queue.SimpleQueue(), {}
    for i, (_, _, url) in enumerate(links):
        todo.put((i, url))

    def work():
        while True:
            try:
                i, url = todo.get_nowait()
            except queue.Empty:
                return
            try:
                res = check_site(url)
            except Exception as e:               # noqa: BLE001
                res = "unreachable", str(e)[:120]
            done.put((i, res))

    for _ in range(min(workers, len(links))):
        threading.Thread(target=work, daemon=True).start()
    end = time.monotonic() + deadline
    while len(results) < len(links):
        try:
            i, res = done.get(timeout=max(0, end - time.monotonic()))
        except queue.Empty:
            break
        results[i] = res
    late = ("not checked", f"no result within the {deadline}s time limit")
    return [{"section": s, "name": n, "url": u, "state": st, "detail": d}
            for (s, n, u), (st, d) in
            ((link, results.get(i, late)) for i, link in enumerate(links))]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=REPO_ROOT,
                    help="directory holding the list files (default: the repository)")
    ap.add_argument("--months", type=float, default=36,
                    help="inactivity months before an active entry is attic'd (default: 36)")
    ap.add_argument("--revive-months", type=float, default=12,
                    help="recent-activity months for an attic entry to be revived (default: 12)")
    ap.add_argument("--apply", action="store_true",
                    help="perform the moves in the list files")
    ap.add_argument("--check-sites", action="store_true",
                    help="also probe website/app links and report them (never moves anything)")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    args = ap.parse_args()

    docs = lists.load(args.root)
    _proxy = any(os.environ.get(k) == "proxy-injected" for k in ("GH_TOKEN", "GITHUB_TOKEN"))
    if not token() and not _proxy:
        sys.exit("error: set GH_TOKEN or GITHUB_TOKEN (GitHub API requires auth).")

    plan = plan_moves(docs, repo_status, datetime.now(timezone.utc),
                      args.months, args.revive_months)
    site_results = check_sites(docs) if args.check_sites else None
    groups = [("Emerging -> README", EMERGING, README),
              ("Stale -> Attic", None, ATTIC_FILE),
              ("Attic -> active", ATTIC_FILE, None)]

    def in_group(m, src, dst):
        return (src is None or m.src == src) and (dst is None or m.dst == dst) \
            and not (src is None and m.src == ATTIC_FILE)

    if args.format == "json":
        out = {
            "moves": [m._asdict() for m in plan.moves],
            "flags": plan.flags, "check_errors": plan.errors,
        }
        if site_results is None:
            out["sites_unchecked"] = plan.sites
        else:
            out["sites"] = site_results
        print(json.dumps(out, indent=2))
    else:
        for title, src, dst in groups:
            ms = [m for m in plan.moves if in_group(m, src, dst)]
            print(f"## {title} ({len(ms)})")
            for m in ms:
                print(f"  - {m.name} [{m.section}] {m.src} -> {m.dst}: {m.detail}")
            print()
        if plan.flags:
            print(f"## Flagged for manual review ({len(plan.flags)})")
            for f in plan.flags:
                print(f"  - {f}")
        if site_results is None:
            print(f"\n{plan.sites} website/app entries not auto-checked "
                  "(use --check-sites, or curate by hand).")
        else:
            review = [r for r in site_results if r["state"] != "up"]
            late = sum(r["state"] == "not checked" for r in site_results)
            print(f"\n## Website links (report only; {len(site_results) - late} checked, "
                  f"{len(site_results) - len(review)} up"
                  + (f", {late} not checked)" if late else ")"))
            for r in review:
                print(f"  - {r['name']} [{r['section']}] {r['url']}: "
                      f"{r['state']} ({r['detail']})")
        if plan.errors:
            print(f"{plan.errors} repo check(s) failed.")

    if args.apply:
        lists.save(apply_plan(docs, plan), args.root)
        print(f"\napplied: {len(plan.moves)} move(s).", file=sys.stderr)

    sys.exit(2 if plan.errors else 0)


if __name__ == "__main__":
    main()
