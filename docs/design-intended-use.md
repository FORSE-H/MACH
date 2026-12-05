# Design note: `mach:intendedUse` — research vs. care context

**Status:** DESIGN ONLY — not built. Deferred until MACH is stable (user's call, 2026-11-22). Phase-2 enrichment.

## Problem

Users can't tell whether an entry (especially a model) is a research tool or something usable in actual patient care. "MONAI" or "OpenMRS" give no signal about clinical readiness. This is genuinely confusing and no catalog answers it.

## Hard constraint

**Verifiable and deterministic, or not at all.** No AI-guessed clinical-fitness judgement. "Good for care" is a regulatory/validation fact that is NOT in a repo — so the field must describe *intended-use category*, never assert safety, validation, or clearance.

## The field

- `mach:intendedUse`: one of
  - **`research`** — built for study, benchmarking, teaching; not patient care
  - **`infrastructure`** — runs in/around care but is not a medical device (EHR, FHIR server, imaging viewer, interoperability, standards, data sources)
  - **`clinical-needs-clearance`** — could inform diagnosis/treatment; a medical device that requires FDA/CE clearance to deploy. MACH flags that clearance is *required*, **never** that it is *held*.
- `mach:intendedUseBy`: lineage — `rule:category` | `curator` (mirrors `mach:subcategoryBy`)
- Unset → displays **"not classified"** (same honesty as signal-less entries showing "not auto-scored"). Never guess.

## Deterministic rule (category-driven + curator override)

| category | intendedUse | basis |
|---|---|---|
| `datasets` | `research` | benchmarks/cohorts aren't deployed to patients |
| `ai-ml-models` | `research` | see models note below |
| `software` | `infrastructure` | platforms/tools, not devices |
| `specs`, `data-sources`, `catalogs` | `infrastructure` | standards/references |
| `hardware` | `clinical-needs-clearance` | already carries the device caveat |
| known SaMD (any category) | `clinical-needs-clearance` | **curator override only — never inferred** |

## Models → `research` (evidence-backed, not a guess)

Verified 2026-11-22:
- **0 of 34 model entries in MACH claim any regulatory clearance** (repo scan).
- **No openly-licensed medical AI model carries its own FDA/CE clearance** (structural: clearance needs a frozen validated build + a liable manufacturer; "anyone can fork" breaks both). Clearance attaches to proprietary builds that may *embed* open models as a certified component.
- **Exemplar to cite — TotalSegmentator's own README:** "This is not a medical device and is not intended for clinical usage. However, it is part of several FDA-approved products, where it has been certified as a component of the overall system."
- Extra deterministic signal: several models are `CC-BY-NC-ND-4.0` (conch, uni, uni2-h, virchow2, neuro-jepa) — license-locked out of commercial/clinical use regardless of regulation.

**Standing caveat shown on every `research` model (and `clinical-needs-clearance`):**
> Open medical-AI models are research-use. None is itself FDA-cleared or CE-marked; clinical deployment happens through certified proprietary products that may embed these as components. MACH does not assess clearance.

## Site wording (why.html / entry pages) — defensible

> Open source is strong where healthcare is *studied* and thin where it is *practiced* — partly because the clinic has requirements openness alone doesn't satisfy: validation, regulatory clearance, and a liable manufacturer. MACH makes the open building blocks visible; the certified products that reach the clinic are often built on top of them.

## Honesty guards

- Never label anything "approved for care" / "clinically validated" — unverifiable regulatory claims, high liability.
- "research-use" describes the open artifact's *own* status, not a claim it never touches patients (it can, re-validated inside a cleared proprietary wrapper).
- "Open" is a spectrum: open-weights ≠ open-source ≠ permissively licensed; NC licenses independently block commercial/clinical use.

## Related
- Mirrors the deterministic classifier in `scripts/classify.py` (`mach:subcategoryBy`).
- Same principle as the hardware always-on caveat.
- Fits the rule-based-judgement direction (no hand-written/AI-guessed verdicts).
