# Design note: CI to scan & archive catalog repos (OpenSSF self-scan + Software Heritage)

**Status:** DESIGN ONLY — build later (user's call, 2026-11-23). Two related new features. A correctness/coverage improvement, fits the "stable" goal.

## Where this lives — IMPORTANT

Both produce **signals** (ssf_score, swhid) that flow through the harvester into signals.json.
They belong in **`mach-render-deploy`** (the harvester), NOT the static MACH site repo. The
harvester already has repo iteration, HTTP clients, and the HarvestedField/lineage model
(e.g. `adapters/openssf_client.py`). Building these as CI in the static repo would duplicate
that machinery. So: new adapters/jobs in render-deploy, exported to signals.json, then synced
to MACH as today.

---

## Feature 1 — OpenSSF self-scan (fix the 76% coverage gap)

**Problem (measured 2026-11-23):** OpenSSF's hosted API only covers **60 of 241 entries (24%)**.
The other 181 show "not scored" — not a bug, they're simply not in OpenSSF's precomputed DB
(verified: `api.securityscorecards.dev` returns 404 for `mims-harvard/ToolUniverse`, 200 for MONAI).
`adapters/openssf_client.py` deliberately READS the hosted API rather than running Scorecard
("heavy, token-hungry"). That keeps cost low but leaves most entries blank.

**Fix:** run OpenSSF Scorecard OURSELVES on catalog repos, on a schedule, to lift coverage.

- Use the official `ossf/scorecard-action` (GitHub Action) or the `scorecard` CLI in a scheduled
  workflow. Needs a GitHub token (read-only, repo scope) for API-rate headroom.
- Iterate catalog repos (GitHub only — Scorecard is GitHub-only; skip GitLab/Codeberg/Bitbucket
  per the multi-forge harvester). ~200 repos.
- Batch + cache: only (re)scan a repo whose last scan is older than N days; a full weekly pass is
  likely fine. Store `ssf_score`, `ssf_date`, and the key checks as HarvestedField with
  `source_id="openssf"` (same shape the hosted-API client already emits — the display needs no change).
- Cost caution: ~200 scans/week is real CI time (each ~1-2 min). Stagger/matrix it; consider
  only scanning Adopt/Assess repos first.

**Honest framing to keep:** Scorecard measures security *hygiene/process*, not code quality or
clinical safety. Never fold into the Adopt/Assess judgement (separate axis) — already the rule.

**Fallback stays:** where our own scan hasn't run, keep reading the hosted API; where neither has
a result, the page already shows "not scored" (fixed 2026-11-23, commit 66c7f0b).

---

## Feature 2 — Software Heritage archival + SWHID

**Goal:** permanently archive every catalog repo in Software Heritage (SWH) and store the SWHID,
so entries point at an immutable, citable snapshot even if the upstream repo disappears.

**Mechanism:** SWH "Save Code Now" API — POST a repo URL, SWH schedules archival, then the
snapshot is addressable by SWHID. A scheduled job submits catalog repo URLs and records the
returned SWHID per entry.

**BLOCKER — fix FIRST (from memory `project_credibility_moves`):**
> SWHID format is BROKEN — `swh:1:ori:` isn't valid, the resolver rejects it. Repos ARE archived
> in SWH, but the identifier format we store/claim is wrong.

So before a CI mass-produces MORE SWHIDs:
1. Determine the correct SWHID to store. `swh:1:ori:<sha1(origin-url)>` is an *origin* id and the
   archive.softwareheritage.org resolver does NOT treat it as a resolvable object. Prefer a
   **snapshot** id `swh:1:snp:<hash>` (what several entries already carry, e.g. physionet, ilastik)
   — that IS resolvable. Confirm which form resolves, standardise on it.
2. Audit existing `mach:swhid` values: which are `ori:` (broken) vs `snp:` (good). Fix/ re-fetch
   the broken ones.
3. THEN build the CI: for each repo, Save-Code-Now → poll for the resulting snapshot → store the
   `swh:1:snp:` SWHID with lineage `mach:swhidBy: "software-heritage"` + the archival date.

**Nice-to-have:** link each SWHID to its resolvable archive.softwareheritage.org URL on the entry
page (only once the format is confirmed resolvable — don't link a broken id).

---

## Build checklist (when ready)

OpenSSF self-scan:
1. New scheduled workflow in render-deploy running `ossf/scorecard`.
2. Adapter/merge so self-scanned scores feed the same `ssf_*` fields (hosted-API client stays as fallback).
3. Export → signals.json → sync to MACH. No display change needed.

Software Heritage:
1. FIX SWHID format first (audit `ori:` vs `snp:`, standardise on resolvable `snp:`).
2. New adapter: Save-Code-Now submit + poll + store `swh:1:snp:` + date.
3. Scheduled job over catalog repos; export SWHID into entries/signals.
4. Link resolvable SWH archive URL on entry pages.

## Related
- `adapters/openssf_client.py` (current hosted-API reader).
- [[project_credibility_moves]] — the SWHID-format bug + "repos ARE archived in SWH".
- [[project_multiforge_harvester]] — repo iteration already handles GitLab/Codeberg/Bitbucket;
  note Scorecard is GitHub-only.
- Same deterministic-lineage pattern as the licence/subcategory work.
