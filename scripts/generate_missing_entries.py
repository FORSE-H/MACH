#!/usr/bin/env python3
"""generate_missing_entries.py — scaffold entry JSON-LD from harvested signals.

Closes the seed->entry gap: any identifier present in data/signals.json that has
no entry file yet gets a valid entries/<folder>/<id>.jsonld built from its
HARVESTED FACTS (description, licence, language, keywords) + the deterministic
subcategory classifier. Same reliability principle as the scorer: entries are
derived from lineage-bearing signals, not hand-transcribed.

This NEVER harvests and NEVER invents a scored field. It only reads what the
harvest already produced. Judgement (Adopt/Assess/Caution) stays with the scorer
and is never written here. A field is emitted only when a real harvested value
backs it; otherwise it is omitted or set to an honest sentinel (and flagged).

Usage:
    python scripts/generate_missing_entries.py --check     # dry run + report
    python scripts/generate_missing_entries.py --write     # create the files
    python scripts/generate_missing_entries.py --write --validate  # + gate
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

# Reuse the deterministic subcategory classifier.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import classify as _classify  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SIGNALS_PATH = ROOT / "data" / "signals.json"
ENTRIES_DIR = ROOT / "entries"
TAXONOMY = ROOT / "data" / "taxonomy" / "categories.yaml"

CONTEXT = "../../data/context/mach.jsonld"
GH_TREE = "https://github.com/FORSE-H/MACH/tree/main/entries"

# @type per category — taken verbatim from existing entries so generated files
# match the catalogue's conventions exactly.
TYPES: dict[str, list[str]] = {
    "software": ["schema:SoftwareApplication", "schema:SoftwareSourceCode"],
    "ai-ml-models": [
        "schema:SoftwareApplication",
        "schema:SoftwareSourceCode",
        "mach:MLModel",
    ],
    "ai-tooling": ["schema:SoftwareApplication", "schema:SoftwareSourceCode"],
    "datasets": ["schema:Dataset"],
    "data-sources": ["schema:DataCatalog", "mach:DataSource"],
    "specs": ["schema:TechArticle", "mach:Spec"],
    "hardware": ["schema:Product", "schema:SoftwareSourceCode"],
    "catalogs": ["schema:DataCatalog"],
}

REQUIRED = [
    "identifier",
    "name",
    "description",
    "url",
    "mach:category",
    "mach:editorialReviewedAt",
    "mach:evidence",
]


def _category_folders() -> dict[str, str]:
    """category id -> folder, from the taxonomy (source of truth)."""
    y = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))
    return {c["id"]: c.get("folder", c["id"]) for c in y.get("categories", [])}


def _load_signals() -> dict:
    return json.loads(SIGNALS_PATH.read_text(encoding="utf-8"))


def _existing_identifiers() -> set[str]:
    ids: set[str] = set()
    for p in ENTRIES_DIR.rglob("*.jsonld"):
        if p.name.startswith("_"):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # An unreadable/malformed existing entry is not this script's concern
            # (validate.yml gates entry JSON). Skip it when scanning for which
            # identifiers already have a file.
            continue
        if d.get("identifier"):
            ids.add(d["identifier"])
    return ids


def _facts(entry: dict) -> dict[str, dict]:
    """field_name -> fact dict (value, source_id, fetch_status), only fetch ok."""
    out: dict[str, dict] = {}
    for f in entry.get("facts") or []:
        if f.get("fetch_status") == "ok" and f.get("value") is not None:
            out[f["field_name"]] = f
    return out


def _evidence(sig: dict) -> list[dict]:
    """>=1 live evidence URL, from harvested links. Repo (or url) always yields one."""
    ev: list[dict] = []
    repo = sig.get("code_repository")
    url = sig.get("url")
    signals = sig.get("signals") or {}
    homepage = signals.get("homepage")
    if repo:
        ev.append(
            {
                "@type": "schema:WebPage",
                "url": repo,
                "mach:evidenceType": "primary-repo",
            }
        )
    if homepage and homepage not in (repo, url):
        ev.append(
            {
                "@type": "schema:WebPage",
                "url": homepage,
                "mach:evidenceType": "documentation",
            }
        )
    # Package registry evidence when the harvester discovered one.
    for key, label in (
        ("discovered_pypi", "https://pypi.org/project/{}/"),
        ("discovered_hf", "https://huggingface.co/{}"),
    ):
        val = signals.get(key)
        if val:
            ev.append(
                {
                    "@type": "schema:WebPage",
                    "url": label.format(val),
                    "mach:evidenceType": "package-registry",
                }
            )
    if not ev and url:
        ev.append(
            {"@type": "schema:WebPage", "url": url, "mach:evidenceType": "primary-repo"}
        )
    return ev


def build_entry(sig: dict, folder: str, today: str) -> tuple[dict | None, list[str]]:
    """Build one entry dict from a signals record. Returns (entry, flags).
    entry is None (with a reason flag) if required data is missing."""
    flags: list[str] = []
    ident = sig.get("identifier")
    name = sig.get("name")
    category = sig.get("category")
    url = sig.get("url") or sig.get("code_repository")
    if not ident or not name or not category or not url:
        return None, [f"{ident or '?'}: missing identifier/name/category/url — skipped"]
    # Identifier becomes a filename and an @id path segment: it must be a plain
    # slug, never a path that could escape the entries folder. Refuse anything with
    # a separator, '..', or whitespace rather than write a file outside the tree.
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", ident):
        return None, [f"{ident!r}: identifier is not a safe slug — skipped"]

    facts = _facts(sig)
    signals = sig.get("signals") or {}

    # description — harvested; honest sentinel + flag if truly absent.
    desc_fact = facts.get("description")
    if desc_fact and desc_fact.get("value"):
        description = desc_fact["value"]
    else:
        description = name  # minimal honest placeholder (name), flagged for review
        flags.append(f"{ident}: no harvested description — used name; review")

    # licence — tell it as it is. Not every licence is SPDX, and that's fine.
    #   - a real value (SPDX or otherwise) is used verbatim;
    #   - GitHub's "NOASSERTION" means the detector couldn't MAP it to SPDX — a
    #     licence may well exist (e.g. 3D Slicer's BSD-style licence), so we must
    #     NOT claim "no licence file". Represent it honestly as unverified, with a
    #     note, and flag it for a human to record the real licence;
    #   - a genuinely absent licence fact -> LicenseRef-no-license-file.
    lic_fact = facts.get("license")
    license_value = lic_fact["value"] if lic_fact and lic_fact.get("value") else None
    license_note = None
    if license_value and license_value.strip().upper() == "NOASSERTION":
        license_value = "LicenseRef-unverified"
        license_note = (
            "A licence was present but the automated detector could not "
            "map it to an SPDX identifier; not yet verified against the "
            "repository's LICENSE file."
        )
        flags.append(
            f"{ident}: licence not SPDX-identified (NOASSERTION) — "
            "LicenseRef-unverified; record the real licence on review"
        )
    elif not license_value:
        license_value = "LicenseRef-no-license-file"
        flags.append(f"{ident}: no harvested licence — LicenseRef-no-license-file")

    entry: dict = {
        "@context": CONTEXT,
        "@id": f"{GH_TREE}/{folder}/{ident}",
        "@type": TYPES.get(category, ["schema:CreativeWork"]),
        "identifier": ident,
        "name": name,
        "description": description,
        "url": url,
    }
    if sig.get("code_repository"):
        entry["codeRepository"] = sig["code_repository"]

    entry["license"] = license_value
    if license_note:
        entry["mach:licenseNote"] = license_note

    # dateModified from last commit (date part only), if harvested.
    last_commit = signals.get("repo_last_commit")
    if last_commit:
        entry["dateModified"] = str(last_commit)[:10]

    lang = signals.get("primary_language")
    if lang:
        entry["programmingLanguage"] = [lang]

    topics = signals.get("topics")
    if isinstance(topics, list) and topics:
        entry["keywords"] = topics[:12]

    entry["mach:governance"] = "community"  # default per project decision; spot-check
    entry["mach:category"] = category
    entry["mach:editorialReviewedAt"] = today

    # Deterministic subcategory (reuses classify.py rules). Subcategory is
    # optional and not a required field, so if the classifier can't run for this
    # entry we leave it unset and record a flag rather than failing the whole
    # entry — but we surface the reason instead of swallowing it silently.
    try:
        sub, how = _classify.classify(entry)
        if sub:
            entry["mach:subcategory"] = sub
            entry["mach:subcategoryBy"] = how
    except Exception as exc:  # noqa: BLE001 — optional field; never block an entry on it
        flags.append(f"{ident}: subcategory classification skipped ({exc})")

    entry["mach:evidence"] = _evidence(sig)
    entry["mach:autoGenerated"] = (
        True  # provenance: this file was scaffolded from signals
    )

    # Model-specific fields the schema expects (best-effort + flag the unharvestable).
    if category == "ai-ml-models":
        entry["mach:weightsLicense"] = license_value
        entry["mach:trainingDataSummary"] = "Not specified."
        entry["mach:intendedUse"] = description
        flags.append(
            f"{ident}: model — weightsLicense defaulted to licence; "
            "trainingDataSummary/intendedUse need review"
        )

    return entry, flags


def generate(write: bool) -> tuple[list[Path], list[str], list[str]]:
    """Return (created_paths, flags, skipped)."""
    folders = _category_folders()
    data = _load_signals()
    existing = _existing_identifiers()
    today = datetime.now(timezone.utc).date().isoformat()

    created: list[Path] = []
    flags: list[str] = []
    skipped: list[str] = []

    for sig in data.get("entries", []):
        ident = sig.get("identifier")
        if not ident or ident in existing:
            continue
        category = sig.get("category")
        folder = folders.get(category)
        if not folder:
            skipped.append(f"{ident}: unknown category '{category}' — skipped")
            continue
        entry, ent_flags = build_entry(sig, folder, today)
        flags.extend(ent_flags)
        if entry is None:
            skipped.extend(ent_flags)
            continue
        out = ENTRIES_DIR / folder / f"{ident}.jsonld"
        if write:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(
                json.dumps(entry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        created.append(out)

    return created, flags, skipped


def validate(paths: list[Path]) -> list[str]:
    """json.load + required-field check (same contract as validate.yml). Returns errors."""
    errors: list[str] = []
    for p in paths:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{p}: invalid JSON — {exc}")
            continue
        for field in REQUIRED:
            if field not in d or d[field] in (None, "", []):
                errors.append(f"{p}: missing required field '{field}'")
        if "license" not in d or not d["license"]:
            errors.append(f"{p}: missing required field 'license'")
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--write", action="store_true", help="create the files (default: dry run)"
    )
    ap.add_argument(
        "--check", action="store_true", help="dry run + report (write nothing)"
    )
    ap.add_argument(
        "--validate",
        action="store_true",
        help="validate generated files; exit 1 on error",
    )
    args = ap.parse_args()
    do_write = args.write and not args.check

    created, flags, skipped = generate(write=do_write)

    verb = "Created" if do_write else "Would create"
    print(
        f"{verb} {len(created)} entries from signals.json "
        f"({len(_existing_identifiers())} already exist)."
    )
    if skipped:
        print(f"\nSkipped {len(skipped)} (cannot build a valid entry):")
        for s in skipped:
            print(f"  - {s}")
    if flags:
        print(f"\n{len(flags)} spot-check flags (harvest gaps defaulted):")
        for f in flags:
            print(f"  ! {f}")

    if args.validate and do_write:
        errors = validate(created)
        if errors:
            print(f"\nVALIDATION FAILED ({len(errors)}):", file=sys.stderr)
            for e in errors:
                print(f"  {e}", file=sys.stderr)
            return 1
        print(
            f"\nValidation: all {len(created)} generated files pass required-field + JSON checks."
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
