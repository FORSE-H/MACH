# Design note: test suite for MACH

**Status:** DESIGN — build fresh, not at the tail of a long session. 2026-11-25.

## Why (the honest reason)

MACH has **no tests for the site / search**, and that is exactly why the search
broke three times in one session (cross-scope ReferenceError, collapse-to-1,
filters not resetting). Every one of those would have been caught by a single
functional test. The lesson: **lots of tests, functional ones especially.**

## What exists today

- **Backend (`mach-backend`):** has `tests/` (pytest) and `ci.yml` runs ruff +
  pytest. Harvester/lineage/scoring have some coverage. Extend, don't start over.
- **MACH site repo:** **nothing.** The Python scripts (audit_licenses, classify,
  check_*, generators) and the inline JS in `index.html` (search, filters) are
  untested. `validate.yml` checks JSON/field rules on entries, not code behaviour.

## The gap that hurt: functional UI tests

`index.html` has two IIFEs (filters + semantic search) that share state through
`window.MACHFilters`. Pure unit testing is awkward (inline JS, no modules), so the
right tool is a **headless browser functional test** that loads the real page and
drives it like a user.

### Priority 1 — Search / filter functional tests (Playwright)

Load `index.html` (served locally or `file://`), then assert behaviour. These
exact cases would have caught today's bugs:

1. Type **`python`** → results shown is "all Python entries" (~97), not 1, not 7.
   (keyword → local language filter path)
1b. Type **`MIT license`** → shows the MIT/permissive entries (~59), not "no strong
    matches". **KNOWN BUG (2026-11-25):** licence keywords aren't routed to the
    local licence filter yet — only languages are. The fix (extend the keyword
    router to licences: MIT/Apache/GPL/BSD → permissive/copyleft bucket) must be
    made WITH this test, so it can't regress language routing.
2. Type a **phrase** ("MCP server for FHIR") → semantic path runs, MCP servers
   rank first (needs the API, or stub `/search`).
3. **Search, then click a CATEGORY / JUDGEMENT / LICENSE filter chip** → the
   search view clears and the filtered list shows (the "filters do nothing after
   search / no reset" bug).
4. **Clear** link / changing the query returns to the full catalogue.
5. The search box is visible & the placeholder is readable (guards the earlier
   invisible-search regression).

Stub the `/search` API in the test (fixture JSON of hits) so tests are fast,
deterministic, and don't depend on the Render service waking.

### Priority 2 — Python script unit tests (pytest, in MACH repo)

- `audit_licenses.py` — given fixture signals.json + entries, asserts the
  CONFLICT/RECONCILED/NO-HARVEST counts; the SPDX `-only/-or-later` folding.
- `classify.py` — a known entry classifies to the expected subcategory + lineage.
- `check_placeholders.py` / `check_entry_leaks.py` — catches an injected
  placeholder / cross-entry leak; passes on a clean fixture.
- `generate_entry_pages.py` — renders a fixture entry; asserts the curated-licence
  override, the citation "as of" stamp, field-aware "not scored".

### Priority 3 — extend backend tests

- harvester licence resolution (SPDX-from-text), the forge clients (mocked HTTP),
  `export_signals.py` shape, the fact/lineage/history writes.

## Wiring into CI

- MACH repo: a `test.yml` workflow — pytest for the scripts, and the Playwright
  functional tests (Node + `@playwright/test`), run on every push / PR that
  touches `index.html` or `scripts/`.
- Keep it fast: stub external APIs; don't hit Render or GitHub in tests.

## Build order (when fresh)

1. Set up Playwright in the MACH repo; write the 5 search/filter functional tests
   above. **This is the highest-value piece** — it directly prevents today's class
   of bug.
2. Add pytest for the scripts (Priority 2).
3. Wire both into `test.yml` CI.
4. Extend backend tests (Priority 3) separately.
