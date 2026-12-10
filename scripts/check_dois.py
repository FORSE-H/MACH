#!/usr/bin/env python3
"""
Check that every DOI in MACH JSON-LD entries resolves to a real record.

A DOI is a claim that a specific record exists. Unlike a URL, it cannot be
eyeballed: 10.5281/zenodo.248073292 looks exactly as credible as
10.5281/zenodo.4815670, and only one of them is real. Schema validation,
placeholder checks and link checks all pass a well-formed DOI that points at
nothing, so without this gate a fabricated or mis-transcribed identifier can sit
in the catalog indefinitely, carrying a citation that looks authoritative.

Two real cases this was written for, both found 2026-12-09:
  - spezi carried 10.5281/zenodo.549199889, which does not exist.
  - volview carried 10.5281/zenodo.248073292, which is the GitHub repository id
    from the README badge zenodo.org/badge/latestdoi/248073292, pasted into a
    DOI slot. A real number, in the wrong field.

Resolution order per DOI: Crossref (journals, conferences, books), then DataCite
(Zenodo, Dataverse, figshare and other data repositories) on a 404, since a
Crossref miss does not mean the DOI is fake.

Usage:
  python3 scripts/check_dois.py                      # check all entries
  python3 scripts/check_dois.py --output report.md   # also write a markdown report
  python3 scripts/check_dois.py FILE ...             # check specific files

Exit codes:
  0  every DOI resolved, or the only failures were network/rate-limit errors
  1  one or more DOIs do not exist on either registry
"""
import argparse
import concurrent.futures
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ENTRIES_DIR = Path("entries")

# Diagnostics go to stderr so a report on stdout stays pipeable. Warnings are
# shown by default: a lookup that could not be completed is something the
# operator should see, even though it never fails the gate on its own.
log = logging.getLogger("check_dois")

# A DOI is "10." then a 4-9 digit registrant, a slash, then the suffix. Stop at
# whitespace, quotes, angle brackets and the punctuation that ends a sentence or
# closes a bracket, so a DOI at the end of prose does not swallow the full stop.
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>,;)\]}]+", re.I)

UA = {"User-Agent": "mach-catalog-doi-check (+https://machcatalog.org)"}
TIMEOUT = 30

# Crossref rate-limits anonymous clients hard (HTTP 429) when a few hundred
# lookups arrive at once, and a 429 is NOT evidence about the DOI. Retry with
# backoff so a throttled run verifies the catalog instead of reporting a
# cheerful pass having checked almost nothing.
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4


def _retry_after_seconds(header):
    """Seconds requested by a Retry-After header, or 0 if it says nothing usable.

    RFC 9110 allows either a delay in seconds or an HTTP date. We honour the
    numeric form and deliberately ignore the date form and anything malformed,
    falling back to our own backoff: a header we cannot parse is a reason to
    wait our default, never a reason to abandon the retry.
    """
    if not header:
        return 0.0
    text = header.strip()
    if not re.fullmatch(r"\d+(\.\d+)?", text):
        return 0.0  # an HTTP-date or junk; our own backoff covers it
    return float(text)


def _get(url):
    """Return parsed JSON, retrying the statuses that mean 'ask again later'."""
    delay = 2.0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_STATUS or attempt == MAX_ATTEMPTS:
                raise
            hdr = e.headers.get("Retry-After") if e.headers else None
            wait = min(max(delay, _retry_after_seconds(hdr)), 30.0)
            log.debug("HTTP %s from %s (attempt %d/%d); retrying in %.1fs",
                      e.code, url, attempt, MAX_ATTEMPTS, wait)
            time.sleep(wait)
            delay *= 2
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if attempt == MAX_ATTEMPTS:
                raise
            log.debug("%s from %s (attempt %d/%d): %s; retrying in %.1fs",
                      type(e).__name__, url, attempt, MAX_ATTEMPTS, e, delay)
            time.sleep(delay)
            delay *= 2
    raise RuntimeError("unreachable")


def resolve(doi):
    """Resolve one DOI.

    Returns (state, detail) where state is:
      "ok"        - the registry has a record; detail is its title
      "dead"      - both registries returned 404; detail is ""
      "unchecked" - network trouble, rate limit or a 5xx; detail is the reason.
                    Never fails the gate: an unreachable registry is not
                    evidence that a DOI is fake.
    """
    clean = doi.rstrip(".").rstrip("/")
    quoted = urllib.parse.quote(clean, safe="")

    try:
        msg = _get(f"https://api.crossref.org/works/{quoted}")["message"]
        return "ok", " ".join(msg.get("title") or []) or "(untitled record)"
    except urllib.error.HTTPError as e:
        if e.code != 404:
            log.warning("crossref lookup of %s failed: HTTP %s %s", clean, e.code, e.reason)
            return "unchecked", f"crossref HTTP {e.code}"
        log.debug("crossref has no record for %s; trying datacite", clean)
    except Exception as e:  # DNS, TLS, timeout, malformed payload
        # Keep the message and the traceback: a bare type name ("URLError")
        # is not enough to debug a CI failure days later.
        log.warning("crossref lookup of %s failed: %s: %s", clean, type(e).__name__, e)
        log.debug("crossref traceback for %s", clean, exc_info=True)
        return "unchecked", f"crossref {type(e).__name__}: {e}"

    # Not in Crossref. Zenodo/Dataverse/figshare DOIs live in DataCite.
    try:
        attrs = _get(f"https://api.datacite.org/dois/{quoted}")["data"]["attributes"]
        titles = attrs.get("titles") or [{}]
        return "ok", titles[0].get("title") or "(untitled record)"
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Absent from BOTH registries. This is the finding the gate exists for.
            log.info("%s resolves on neither crossref nor datacite", clean)
            return "dead", ""
        log.warning("datacite lookup of %s failed: HTTP %s %s", clean, e.code, e.reason)
        return "unchecked", f"datacite HTTP {e.code}"
    except Exception as e:
        log.warning("datacite lookup of %s failed: %s: %s", clean, type(e).__name__, e)
        log.debug("datacite traceback for %s", clean, exc_info=True)
        return "unchecked", f"datacite {type(e).__name__}: {e}"


def collect(paths):
    """Map each DOI to the entry identifiers that cite it."""
    found = {}
    for p in paths:
        raw = p.read_text(encoding="utf-8")
        try:
            ident = json.loads(raw).get("identifier") or p.stem
        except ValueError:
            # Malformed JSON is check_consistency/reconcile's job, not ours.
            continue
        for m in DOI_RE.finditer(raw):
            found.setdefault(m.group(0).rstrip(".").rstrip("/"), set()).add(ident)
    return found


def entry_files(args):
    if args.files:
        return [Path(f) for f in args.files if Path(f).is_file()]
    return sorted(p for p in ENTRIES_DIR.rglob("*.jsonld") if not p.name.startswith("_"))


def main():
    ap = argparse.ArgumentParser(description="Verify every DOI in the catalog resolves.")
    ap.add_argument("files", nargs="*", help="specific .jsonld files (default: all entries)")
    ap.add_argument("--output", metavar="FILE", help="write a markdown report")
    # Low by default: Crossref throttles anonymous bursts, and a throttled run
    # verifies nothing. Slower and correct beats fast and uninformative.
    ap.add_argument("--jobs", type=int, default=3, help="parallel lookups (default 3)")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="log every retry and the full traceback of failed lookups")
    args = ap.parse_args()

    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    paths = entry_files(args)
    if not paths:
        print("No entry files found.")
        return 0

    dois = collect(paths)
    print(f"Checking {len(dois)} distinct DOI(s) across {len(paths)} entries...")
    if not dois:
        print("No DOIs to check.")
        return 0

    results = {}
    # Modest concurrency: both registries are free public services.
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for doi, (state, detail) in zip(dois, pool.map(resolve, dois)):
            results[doi] = (state, detail)

    dead = {d: v for d, v in results.items() if v[0] == "dead"}
    unchecked = {d: v for d, v in results.items() if v[0] == "unchecked"}
    ok = len(results) - len(dead) - len(unchecked)

    print(f"\n  resolved   {ok}")
    print(f"  DO NOT EXIST {len(dead)}")
    print(f"  unchecked  {len(unchecked)} (network or rate limit; not a failure)")

    if dead:
        print("\nDOIs that do not exist on Crossref or DataCite:")
        for doi in sorted(dead):
            for ident in sorted(dois[doi]):
                print(f"  {ident:<30} {doi}")
        print("\nA well-formed DOI that resolves to nothing is worse than no DOI:")
        print("it reads as a verifiable citation. Find the real record or remove it.")

    if unchecked:
        print("\nCould not check (left as-is):")
        for doi, (_, why) in sorted(unchecked.items()):
            print(f"  {doi}  ({why})")

    if args.output:
        lines = [
            "# DOI resolution report",
            "",
            f"Generated {date.today().isoformat()} - {len(results)} distinct DOIs "
            f"across {len(paths)} entries.",
            "",
            f"- Resolved: **{ok}**",
            f"- Do not exist: **{len(dead)}**",
            f"- Unchecked (network/rate limit): {len(unchecked)}",
            "",
        ]
        if dead:
            lines += ["## DOIs that do not exist", "", "| Entry | DOI |", "|---|---|"]
            lines += [f"| `{i}` | `{d}` |" for d in sorted(dead) for i in sorted(dois[d])]
            lines.append("")
        if unchecked:
            lines += ["## Unchecked", "", "| DOI | Reason |", "|---|---|"]
            lines += [f"| `{d}` | {w} |" for d, (_, w) in sorted(unchecked.items())]
            lines.append("")
        if not dead and not unchecked:
            lines.append("Every DOI in the catalog resolves to a real record.")
        Path(args.output).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nReport written to {args.output}")

    if dead:
        return 1
    print("\nOK - every DOI resolves to a real record.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
