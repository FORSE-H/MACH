#!/usr/bin/env python3
"""check_standards_claims.py — fail the build when the site claims alignment to a
metadata standard that no entry actually uses.

WHY THIS EXISTS
---------------
The homepage once stated "Entries are already mapped to these standards in the
JSON-LD" while four of the named vocabularies (MLDCAT-AP, Croissant, DCAT-AP,
ODPS) appeared in exactly zero entries. The namespaces were declared in
data/context/mach.jsonld, which made the claim *look* true to anyone reading the
context file, but a declared prefix that nothing uses maps nothing. The same
unverified sentence had also reached .zenodo.json, which is archival and cited.

That is a credibility failure, not a cosmetic one: it is the kind of claim a
hospital or funder checks. This gate makes it impossible to reintroduce silently.

WHAT IT CHECKS
--------------
For each standard in STANDARDS below:
  * `prefixes` — the JSON-LD prefixes an entry would use if it really were
    mapped to that standard.
  * `claim_pattern` — how the standard is named in prose on the public pages.

It counts how many entries use each prefix, then compares against what the
public files claim.

Buckets:
  * OVERCLAIM (FAILS, exit 1): a public file asserts PRESENT-TENSE alignment
    ("entries are mapped", "aligned with", "conforms to") naming a standard
    whose prefixes appear in zero entries. This is the exact failure above.
  * ROADMAP (OK): the standard is named as a target ("planned", "roadmap",
    "in development", "export target", "not yet"). Naming an ambition is
    honest and must never fail the build.
  * UNUSED-PREFIX (WARN): a prefix declared in the @context that no entry uses.
    Not a failure on its own -- it only becomes one when prose claims it.

Deliberately NOT checked: entries/ files that *describe* a third-party standard
(bio-tools legitimately mentions EDAM; a spec entry describes FHIR). Those are
catalogue content, not MACH's own claims, so only the public claim-surface files
in CLAIM_FILES are scanned.

Exit status:
    0  no OVERCLAIM findings
    1  one or more OVERCLAIM findings

Usage:
    python scripts/check_standards_claims.py
    python scripts/check_standards_claims.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ENTRIES_DIR = Path("entries")
CONTEXT_PATH = Path("data/context/mach.jsonld")

# The public files that speak in MACH's own voice. A claim here is a claim MACH
# makes about itself. entries/ is excluded on purpose: an entry describing FHIR
# is catalogue content, not a claim that MACH implements FHIR.
CLAIM_FILES = [
    Path("index.html"),
    Path(".zenodo.json"),
    Path("README.md"),
    Path("sources.html"),
    Path("taxonomy.html"),
]

# Standards MACH might claim, the prefixes that would prove it, and how the
# standard is written in prose. Add a standard here when the site starts naming
# it, so the gate grows with the claims rather than lagging behind them.
STANDARDS = {
    "CodeMeta": {
        "prefixes": ["codemeta:"],
        "claim_pattern": r"codemeta",
    },
    "MLDCAT-AP": {
        "prefixes": ["mldcat:"],
        "claim_pattern": r"mldcat[- ]?ap",
    },
    "Croissant": {
        "prefixes": ["cr:", "croissant:"],
        "claim_pattern": r"croissant",
    },
    "DCAT-AP": {
        "prefixes": ["dcat:"],
        "claim_pattern": r"dcat[- ]?ap",
    },
    "ODPS": {
        "prefixes": ["odps:"],
        "claim_pattern": r"\bodps\b|bitol",
    },
    "SPDX": {
        "prefixes": ["spdx:"],
        "claim_pattern": r"\bspdx\b",
    },
}

# Present-tense assertions of alignment. These are the phrasings that turn a
# standard's name into a claim about the data as it stands today.
PRESENT_TENSE = re.compile(
    r"(are already mapped|entries are mapped|mapped to these standards"
    r"|aligned with established|is aligned with|fully compliant"
    r"|conforms? to|compliant with)",
    re.IGNORECASE,
)

# Phrasings that mark something as a target rather than a present fact. A
# sentence carrying one of these is a roadmap statement and never fails.
ROADMAP = re.compile(
    r"(roadmap|planned|in development|not yet|export target|roadmap\.|coming"
    r"|will be|future|intend)",
    re.IGNORECASE,
)


def load_entries() -> list[dict]:
    """Every curated entry. Templates (leading _) are not catalogue records."""
    out = []
    for path in sorted(ENTRIES_DIR.rglob("*.jsonld")):
        if path.name.startswith("_"):
            continue
        try:
            out.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            # Malformed JSON is reconcile.py's job to report, not this gate's.
            continue
    return out


def prefix_usage(entries: list[dict]) -> dict[str, int]:
    """How many entries use each prefix, counting nested keys too.

    A standard is only 'used' if a real field carries its prefix, so this walks
    the whole record rather than looking at top-level keys alone.
    """
    counts: dict[str, int] = {}

    def walk(node, seen: set):
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str) and ":" in key:
                    seen.add(key.split(":", 1)[0] + ":")
                walk(value, seen)
        elif isinstance(node, list):
            for item in node:
                walk(item, seen)

    for entry in entries:
        seen: set = set()
        walk(entry, seen)
        for pfx in seen:
            counts[pfx] = counts.get(pfx, 0) + 1
    return counts


def declared_prefixes() -> set[str]:
    """Prefixes declared in the JSON-LD @context."""
    if not CONTEXT_PATH.exists():
        return set()
    try:
        ctx = json.loads(CONTEXT_PATH.read_text(encoding="utf-8")).get("@context", {})
    except (OSError, ValueError):
        return set()
    return {
        f"{k}:" for k, v in ctx.items()
        if isinstance(v, str) and v.startswith("http")
    }


def sentences(text: str) -> list[str]:
    """Split prose into claim-sized chunks.

    Claims and their hedges live in the same sentence, so judging a whole file
    would let one 'planned' excuse an overclaim elsewhere in it.
    """
    stripped = re.sub(r"<[^>]+>", " ", text)
    stripped = re.sub(r"\s+", " ", stripped)
    return re.split(r"(?<=[.!?])\s+", stripped)


def audit() -> tuple[list[dict], list[dict]]:
    """Returns (overclaims, unused-prefix warnings)."""
    entries = load_entries()
    usage = prefix_usage(entries)
    declared = declared_prefixes()

    used_standards = {}
    for name, spec in STANDARDS.items():
        used_standards[name] = sum(usage.get(p, 0) for p in spec["prefixes"])

    overclaims = []
    for path in CLAIM_FILES:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for sentence in sentences(text):
            if not PRESENT_TENSE.search(sentence):
                continue
            if ROADMAP.search(sentence):
                continue  # named as a target, not a present fact
            for name, spec in STANDARDS.items():
                if used_standards[name] > 0:
                    continue
                if re.search(spec["claim_pattern"], sentence, re.IGNORECASE):
                    overclaims.append({
                        "file": str(path),
                        "standard": name,
                        "entries_using": used_standards[name],
                        "sentence": sentence.strip()[:300],
                    })

    warnings = []
    for pfx in sorted(declared):
        if usage.get(pfx, 0) == 0:
            warnings.append({"prefix": pfx, "entries_using": 0})

    return overclaims, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    overclaims, warnings = audit()

    if args.json:
        print(json.dumps({"overclaims": overclaims, "unused_prefixes": warnings}, indent=2))
        return 1 if overclaims else 0

    if warnings:
        print("UNUSED-PREFIX (declared in @context, used by no entry) — warning only:")
        for w in warnings:
            print(f"  {w['prefix']:14} 0 entries")
        print()

    if overclaims:
        print("OVERCLAIM (a public file claims present-tense alignment to a")
        print("standard that no entry uses) — this FAILS the build:")
        for o in overclaims:
            print(f"\n  {o['file']} claims {o['standard']} "
                  f"({o['entries_using']} entries use it)")
            print(f"    \"{o['sentence']}\"")
        print("\nEither map the entries, or reword the claim as a roadmap item")
        print("(\"planned\", \"in development\", \"export target\", \"not yet\").")
        return 1

    print("OK — no standard is claimed in prose that entries do not use.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
