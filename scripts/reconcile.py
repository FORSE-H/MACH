#!/usr/bin/env python3
"""reconcile.py — cross-check the three stores so drift surfaces as a build
signal instead of a silently empty entry page a week later.

The stores:
  * entries/**/*.jsonld   — the curated display records (this repo)
  * data/signals.json     — what the harvester produced (entries[].identifier)
  (seeds.csv is the backend-canonical input; this repo does not hold it, so the
   reconcile here is entries <-> signals; the seed <-> entry side is enforced in
   the backend, where add_resource.py now writes both in step.)

Join key is `identifier` (an entry's identifier field == its filename stem ==
a signals entries[].identifier).

Buckets:
  * MALFORMED (FAILS, exit 1): a genuinely broken store that must block —
      - an entry file that is not valid JSON
      - an entry with no `identifier`
      - two entry files sharing one `identifier` (ambiguous join)
      - a signals record with no `identifier`
    These are the only hard failures. They are real breakage, never normal lag.
  * MISSING-SIGNAL (WARN, never fails): a well-formed entry with no matching
    signal yet. This is the normal add-then-harvest window — the site already
    renders it as "not scored" (generate_entries.py / generate_entry_pages.py),
    so it must NOT fail CI. Failing it would re-create the ordering trap (you
    could never merge an entry before its first harvest).
  * ORPHAN-SIGNAL (WARN): a signal whose identifier has no entry file — a
    worklist item (a removed/renamed entry, or a seed harvested but not yet
    written up), not a failure.

Exit status:
    0  no MALFORMED findings (MISSING-SIGNAL / ORPHAN-SIGNAL never fail)
    1  one or more MALFORMED findings

Usage:
    python scripts/reconcile.py            # human-readable report
    python scripts/reconcile.py --json     # machine-readable (for automation)

Run from the repo root (paths are relative), matching audit_licenses.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ENTRIES = Path("entries")
SIGNALS = Path("data/signals.json")


def _load_entries() -> tuple[dict[str, dict], list[dict]]:
    """Return ({identifier -> entry}, [malformed findings]).

    Unlike generate_entry_pages.load_entries(), which silently skips bad files
    (right for rendering, wrong for a gate), this SURFACES invalid JSON, a
    missing identifier, and duplicate identifiers as malformed findings — that
    is the whole point of the reconcile."""
    entries: dict[str, dict] = {}
    malformed: list[dict] = []
    seen_files: dict[str, str] = {}  # identifier -> first file that claimed it

    for p in sorted(ENTRIES.rglob("*.jsonld")):
        if p.name.startswith("_"):  # per-folder templates
            continue
        rel = f"entries/{p.parent.name}/{p.name}"
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            malformed.append({"kind": "invalid-json", "file": rel, "detail": str(exc)})
            continue
        ident = d.get("identifier")
        if not ident:
            malformed.append({"kind": "missing-identifier", "file": rel, "detail": "no 'identifier' field"})
            continue
        if ident in seen_files:
            malformed.append(
                {
                    "kind": "duplicate-identifier",
                    "file": rel,
                    "detail": f"identifier '{ident}' also in {seen_files[ident]}",
                }
            )
            continue
        seen_files[ident] = rel
        d["_jsonld_path"] = rel
        entries[ident] = d
    return entries, malformed


def _load_signals() -> tuple[dict[str, dict], list[dict], bool]:
    """Return ({identifier -> signal record}, [malformed findings], present).

    `present` is False when signals.json is absent — treated as "nothing
    harvested yet", so every entry becomes MISSING-SIGNAL (all WARN), never a
    hard failure (mirrors the generators tolerating an absent file)."""
    if not SIGNALS.exists():
        return {}, [], False
    try:
        data = json.loads(SIGNALS.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {}, [{"kind": "invalid-json", "file": str(SIGNALS), "detail": str(exc)}], True

    sig: dict[str, dict] = {}
    malformed: list[dict] = []
    for e in data.get("entries", []):
        ident = e.get("identifier")
        if not ident:
            malformed.append(
                {"kind": "signal-missing-identifier", "file": str(SIGNALS), "detail": repr(e)[:120]}
            )
            continue
        sig[ident] = e
    return sig, malformed, True


def reconcile() -> dict:
    entries, entry_bad = _load_entries()
    signals, signal_bad, signals_present = _load_signals()

    malformed = entry_bad + signal_bad
    missing_signal = sorted(i for i in entries if i not in signals)
    orphan_signal = sorted(i for i in signals if i not in entries)

    return {
        "entries_checked": len(entries),
        "signals_present": signals_present,
        "signals_checked": len(signals),
        "malformed": malformed,
        "missing_signal": missing_signal,
        "orphan_signal": orphan_signal,
    }


def main(argv: list[str]) -> int:
    as_json = "--json" in argv
    r = reconcile()
    failed = bool(r["malformed"])

    if as_json:
        print(json.dumps(r, indent=2))
        return 1 if failed else 0

    print(f"Reconcile — {r['entries_checked']} entries vs {SIGNALS}")
    if not r["signals_present"]:
        print("  (signals.json not found — treating all entries as not-yet-harvested)")
    print()
    print(f"  MALFORMED        {len(r['malformed']):>4}  broken data  <- FAILS the gate")
    print(f"  MISSING-SIGNAL   {len(r['missing_signal']):>4}  entry not harvested yet (warn)")
    print(f"  ORPHAN-SIGNAL    {len(r['orphan_signal']):>4}  signal with no entry file (warn)")
    print()

    if r["malformed"]:
        print("MALFORMED — fix these (they block the gate):")
        for m in r["malformed"]:
            print(f"  ! {m['kind']:<22} {m['file']}  — {m['detail']}")
        print()

    if r["missing_signal"]:
        preview = ", ".join(r["missing_signal"][:12])
        more = "" if len(r["missing_signal"]) <= 12 else f", (+{len(r['missing_signal']) - 12} more)"
        print(f"MISSING-SIGNAL (not harvested yet): {preview}{more}")
    if r["orphan_signal"]:
        preview = ", ".join(r["orphan_signal"][:12])
        more = "" if len(r["orphan_signal"]) <= 12 else f", (+{len(r['orphan_signal']) - 12} more)"
        print(f"ORPHAN-SIGNAL (no entry file): {preview}{more}")

    if not failed:
        print("\nOK — no malformed data. Any missing/orphan above is a warning, not a failure.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
