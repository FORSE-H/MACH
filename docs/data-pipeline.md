# MACH Data Pipeline

What happens, where, and in what order — plus the gaps between the intended
design and what the code does today. Based on reading the code in all three
repos (2026-11-24), not memory.

## Repos

| Repo | Public? | Should own |
|------|---------|-----------|
| **mach-backend** | private | seeds + harvester + build + export. The pipeline. |
| **mach-render-deploy** | public | **serving only** — the REST + MCP API over a prebuilt DuckDB. |
| **MACH** | public | the JSON-LD entries + the static site generators. |

## The intended flow (your sketch, cleaned up)

```
 seeds.csv ──read──▶ Harvester ──get metadata──▶  ( forge: stars/licence/health
 (the ONLY           (ingest.py)                    OpenAlex: citations
  hand input)            │                          OSV/OpenSSF, PyPI/HF, ... )
                         ▼
               Add or compare to existing metadata
                         │
                         ▼
               Save OLD value (history/lineage, in DuckDB)
                         │
                         ▼
               Write NEW value  ──▶  DuckDB  ──export──▶ signals.json
                         │
                         ▼
                  Show on website  (generators read signals.json)
                         └──▶ update index / update graph
```

## What the code does today vs. the sketch — two gaps

**GAP 1 — "save old value / compare to existing" doesn't work across runs.**
`ingest.py` builds a **fresh** DuckDB every run (temp file + atomic swap), so
last week's values are gone before the compare happens. The delta check in
`store.write_fields()` only fires when the *same field is written twice within a
single run*. So the change-history on the site is within-run only, not
week-over-week. To match the sketch, the harvester must load the previous DB's
facts/history before rebuilding (or append instead of replace).

**GAP 2 — "write new data (JSON-LD, DB)".** The sketch writes both. The code
writes to **DuckDB only** → `signals.json`. It does **not** generate JSON-LD.
The `entries/*.jsonld` files are hand-maintained (and for software they duplicate
what the seed→harvest path produces). This is the replication to resolve: either
the harvester generates JSON-LD from seeds+signals (one source), or JSON-LD is
dropped for harvestable entries and the site reads signals.json directly.

## Code replication across repos (measured 2026-11-24)

**render-deploy duplicates 28 files from backend** — the entire `core/` +
`adapters/` + `ingest.py` + `export_signals.py`. Its only unique code is
`edges/` (the API/MCP server). After yesterday's sync, backend holds the current
version of all 28. So:

- render-deploy only needs `edges/` + the subset of `core/`/`adapters/` that
  `edges/` imports to **serve** (catalog, scoring, usage, store, embedder, and
  their transitive deps). Everything else there — every forge/enrichment client,
  discovery, harvest, ingest, export_signals — is redundant harvester code.
- This is the cleanup: strip render-deploy to serving-only, after backend can
  run the weekly harvest itself.

## When it runs

- **harvest** — Mondays 05:00 UTC (currently `harvest.yml` in **render-deploy**;
  target: move to backend).
- **sync signals → MACH** — Mondays 06:30 UTC (`sync-signals.yml`), opens a PR.
- **deploy site** — on merge (`update-site.yml`): fetch signals.json, run
  generators, deploy to Pages.

## OPEN ARCHITECTURE FORK — where should the harvester live? (decide fresh)

Finding (2026-11-24): the harvest currently runs in **render-deploy (public)**,
which is why shipping is simple and needs NO cross-repo auth:
- it harvests → writes `mach.duckdb` + `signals.json` → commits both to itself
  (built-in GITHUB_TOKEN, same repo);
- the DuckDB is **baked into the Docker image**, so Render redeploys it to the
  live API on push;
- `signals.json` is public, so MACH pulls it via raw URL (no auth).

**Moving the harvest to backend (private) ADDS complexity** it doesn't have today:
the DuckDB would need a cross-repo push backend → render-deploy (PAT/App), and
signals.json would need a public mirror for MACH to pull (can't raw-fetch a
private repo). The problem we actually want to fix is **code duplication**, not
where the harvest runs.

Two candidate targets — pick one when fresh:
- **A. Keep harvest in render-deploy; fix duplication a different way.** e.g. one
  repo is canonical for the harvester code and the other is generated/synced from
  it, or the shared `core/`+`adapters/` becomes an installable package both use.
  No shipping headache.
- **B. Move harvest to backend anyway**, accepting a cross-repo PAT + a public
  signals mirror. Backend owns everything, at the cost of more moving parts.

## Known facts for whichever path (measured 2026-11-24)

- render-deploy duplicates **28** backend files (all of `core/`+`adapters/`+
  `ingest.py`+`export_signals.py`); its only unique code is `edges/` (serving).
- Serving needs: `edges/*`, `core/{catalog,embedding,facts,schema,scoring,seeds,
  sources,usage}.py`, `adapters/{minilm_embedder,store}.py`.
- **14 files in render-deploy are harvester-only** (deletable once harvest moves,
  or if render stops being the harvester): the 11 forge/enrichment clients +
  `core/discovery.py` + `core/harvest.py` + `core/ports.py`, plus `ingest.py`,
  `export_signals.py`, `harvest.yml`, `seeds.csv`.
- ✅ Done 2026-11-24 (commit bf6e8c5): newer harvester code synced render → backend
  (so backend *could* harvest; not yet wired to run).

## Still-open code issues (independent of the fork)

- GAP 1 — change-history is within-run only (fresh DB each run); to get
  week-over-week deltas the harvester must load the previous DB first.
- GAP 2 — JSON-LD for software entries duplicates the seed→harvest data; decide
  generate-vs-drop.
- Dead-code candidates in backend (standalone, run manually — confirm before
  deleting): `scripts/{suggest_judgement,fetch_swhids,check_urls}.py`.
