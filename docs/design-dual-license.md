# Design note: dual licence — data vs. software code

**Status:** DESIGN ONLY — build tomorrow (user's call, 2026-11-22). A correctness/clarity fix, fits the "stable" goal.

## Problem

A data-source / dataset / catalog entry often has TWO different licences:
- the **data** it indexes (what the entry is *about*), and
- the **code repository** that happens to run or produce it (`codeRepository`).

MACH stores only one `license` field. For PhysioNet it's set to `varies` (correct for the data: open / restricted / credentialed tiers). But the page also shows the harvested `signals.license` = `BSD-3-Clause` (the `MIT-LCP/physionet-build` platform code). A reader sees "the repo says BSD, why does MACH say varies?" — it reads as wrong even though both are correct. They're two different things.

**User's ask (verbatim intent):** show the actual licence of the git repo (software) AND the data licence separately — on ONE entry (do NOT split into two entries; PhysioNet is one resource with two facets).

## Scope — this is a recurring pattern, not just PhysioNet

25 data-sources/datasets/catalogs entries have BOTH a `license` and a `codeRepository`:
clinicaltrials, clinvar, mondo, openalex, physionet, synapse, tcia, agentclinic,
amsterdamumc-db, chi-bench, clin-bhc-summ, clinicare-bench, ehrshot, fhir-agentbench,
healthbench, medagentbench, medalign, medcalc-bench, medhelm, metabonet, … (run the
scan below to regenerate the full list).

```python
# scan for dual-licence candidates
import json; from pathlib import Path
for f in sorted(Path("entries").rglob("*.jsonld")):
    if f.name.startswith("_"): continue
    d=json.load(open(f,encoding="utf-8"))
    if d.get("mach:category") in ("data-sources","datasets","catalogs") and d.get("codeRepository"):
        print(d["identifier"], d.get("license"), d["codeRepository"])
```

## The field

- `license` — licence of **what the entry is about** (the data). Unchanged.
- **`mach:codeLicense`** — NEW, optional — licence of the linked `codeRepository` (the software).
- `mach:codeLicenseVerified` (optional, mirrors `mach:licenseVerified`) and reuse `mach:licenseNote` for the explanation.

Add `mach:codeLicense` (+ `mach:codeLicenseVerified`) to `data/context/mach.jsonld` vocab.

## Auto-fill from the harvester (cheap + deterministic)

The harvester already fetched the code repo's licence — it's `signals.license` in signals.json
(that's literally the value the page shows as "github_api"). So `mach:codeLicense` can be
**populated deterministically from `signals.license`** for these 25 entries, with lineage
`mach:codeLicenseBy: "github_api"`. No guessing. A curator can override where the harvested
value is itself wrong (same pattern as the licence audit — e.g. a repo GitHub mis-detects).

## Display (generate_entry_pages.py `_license_section`)

When `mach:codeLicense` is present and differs from `license`, show both, clearly labelled:

> **Licence**
> **Data:** varies ✓ verified · **Software (platform code):** BSD-3-Clause
> *PhysioNet datasets span open/restricted/credentialed tiers, each with its own DUA; the
> platform code (MIT-LCP/physionet-build) is separately BSD-3-Clause.*

- Label the two rows "Data" and "Software (code repository)" so there's no ambiguity.
- In the lineage table: keep the existing `license` row (curator) AND stop treating the
  harvested `signals.license` as a *conflict* for these entries — it's the CODE licence, now
  explicitly captured in `mach:codeLicense`, not a disagreement about the data licence.

## Audit interaction (scripts/audit_licenses.py)

Right now these 25 entries can show as RECONCILED conflicts ("data licence ≠ harvested"). Once
`mach:codeLicense` captures the harvested value, the audit should treat an entry as **clean**
(not even a conflict) when `signals.license` matches `mach:codeLicense`. That removes the
false "conflict" framing for the whole data-vs-code category — the harvested value isn't
disagreeing, it's describing a different (now-recorded) thing.

## Build checklist (tomorrow)

1. Add `mach:codeLicense` + `mach:codeLicenseVerified` + `mach:codeLicenseBy` to vocab.
2. Script to populate `mach:codeLicense` from `signals.license` for the 25 entries (print a
   diff, let curator eyeball before writing).
3. Update `_license_section` to render Data + Software rows.
4. Update `audit_licenses.py`: entry is clean when `signals.license == mach:codeLicense`.
5. Fix PhysioNet note wording (data vs platform code) — falls out of the above.
6. Regenerate pages; run gates (placeholders, leaks, classify, audit).

## Related
- [[docs/design-intended-use.md]] (same session, same "separate the facets honestly" theme).
- Builds on the licence audit + curated-wins work (commit 4f6d1ad).
- Mirrors the deterministic lineage pattern (`mach:subcategoryBy`, `mach:intendedUseBy`).
