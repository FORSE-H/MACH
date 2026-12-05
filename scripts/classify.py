#!/usr/bin/env python3
"""classify.py — assign each entry's Function (mach:subcategory) deterministically.

Type (mach:category) comes from the entry or its folder. Function is assigned here
by ordered, published rules over the entry's harvested keywords and implemented
standards, with a fallback to name + description text when keywords are empty or
unmatched. If no rule fires, a curator table supplies the value (entries the
rules could not decide).

Every assignment records how it happened via `mach:subcategoryBy`:
  "rule:keyword" | "rule:spec" | "rule:text" | "catalog" | "curator" | "existing" | "fallback".

The allowed Functions per category are defined in data/taxonomy/categories.yaml
and enforced here, so classification can never drift to a free-text value.

Usage:
    python scripts/classify.py                 # apply to all entries
    python scripts/classify.py --check         # report only, write nothing (CI)
    python scripts/classify.py --fallback ...  # optional fallback function if unmatched
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import yaml

ENTRIES_DIR = Path("entries")
TAXONOMY = Path("data/taxonomy/categories.yaml")

FOLDER_TO_CATEGORY: dict[str, str] = {
    "models": "ai-ml-models",
}

# ── Ordered rules: category → [(function, {keyword triggers}, spec substring or None)] ──
RULES: dict[str, list[tuple[str, set[str], str | None]]] = {
    "software": [
        ("medical-imaging", {"dicom", "medical-imaging", "radiology", "whole-slide-imaging",
                             "digital-pathology", "pathology", "computational-pathology",
                             "neuroimaging", "neuro-imaging", "neuroanatomical", "mri", "ct",
                             "microct", "pacs", "image-computing", "microscopy",
                             "cellular-segmentation", "segmentation", "volumetric", "morphometrics",
                             "surface-rendering", "bioimage-analysis", "image-guided-therapy",
                             "surgical-navigation", "pet", "spect", "nuclear-medicine",
                             "tomographic-reconstruction", "image-reconstruction", "meg", "fnirs",
                             "ecog", "seeg", "electrophysiology", "polysomnographic", "eyegaze"}, "dicom"),
        ("interoperability", {"fhir", "interoperability", "hl7", "integration-engine",
                              "openehr", "cdisc", "adam", "rules-engine"}, "fhir"),
        ("clinical-system", {"ehr", "emr", "his", "clinical-decision-support", "decision-support",
                             "hospital-information-system", "tumor-board", "patient-matching"}, None),
        ("privacy-deid", {"de-identification", "deidentification", "pii", "privacy", "redaction",
                          "anonymisation", "anonymization"}, None),
        ("pharmacometrics", {"pharmacometrics", "pk-pd", "pharmacokinetics", "pharmacodynamics", "nlme"}, None),
        ("federated-analytics", {"federated-learning", "federated-analysis"}, None),
        ("bioinformatics-pipeline", {"pipeline", "bioinformatics", "variant-calling", "genomics",
                                     "single-cell", "metagenomes", "microbial", "network-analysis",
                                     "drug-discovery", "molecular-simulation", "signal-processing",
                                     "ecg", "workflow", "cheminformatics", "molecular-descriptors",
                                     "computational-chemistry", "biopython"}, None),
        ("clinical-nlp", {"clinical-nlp", "named-entity-recognition", "ner", "nlp"}, None),
        ("research-platform", {"research-platform", "data-platform", "biobank", "data-management",
                             "annotated-data", "survival-analysis", "statistical", "meta-analysis",
                             "systematic-reviews", "evidence-synthesis", "causal-models",
                             "decision-curve-analysis", "sample-size", "risk-of-bias",
                             "reference-atlas", "simulation", "modelling", "modeling", "mesh"}, None),
        ("mhealth", {"mhealth", "mobile-health", "wearable", "digital-health", "cgm",
                     "continuous-glucose-monitoring", "diabetes", "automated-insulin-delivery",
                     "artificial-pancreas", "closed-loop", "remote-monitoring"}, None),
    ],
    "hardware": [
        ("imaging-hardware", {"mri", "ultrasound", "microscope", "microscopy", "imaging",
                              "ocra", "marcos", "ct", "scanner", "flow-cytometer", "cytometry",
                              "radiology", "medical-imaging"}, None),
        ("biosignal-acquisition", {"ecg", "eeg", "emg", "eog", "biopotential", "biosignal",
                                   "vital-signs", "vitals", "pulse-oximetry", "bci",
                                   "brain-computer-interface", "electrophysiology", "wearable-sensor"}, None),
        ("lab-automation", {"liquid-handling", "lab-robot", "pipetting", "lab-automation",
                            "laboratory-automation", "bioreactor", "furnace"}, None),
        ("therapeutic-device", {"insulin", "insulin-delivery", "artificial-pancreas", "closed-loop",
                                "stimulation", "neurostimulation", "infusion", "pump", "prosthetic"}, None),
        ("point-of-care-device", {"point-of-care", "diagnostic", "diagnostics", "poc", "assay",
                                  "low-cost-diagnostic", "portable"}, None),
    ],
    "ai-ml-models": [
        ("imaging-model", {"medical-imaging", "radiology", "pathology", "segmentation",
                           "whole-slide-imaging", "digital-pathology", "neuroimaging"}, None),
        ("genomics-model", {"genomics", "protein", "protein-language-model", "omics", "sequence"}, None),
        ("clinical-nlp", {"nlp", "ner", "clinical-nlp", "text"}, None),
        ("agent-model", {"llm-agent", "tool-use"}, None),
        ("foundation-model", {"foundation-model", "llm", "large-language-model", "pretrained",
                              "vision-language-model"}, None),
    ],
    "datasets": [
        ("benchmark", {"benchmark", "clinical-benchmark", "evaluation", "eval", "leaderboard",
                       "llm-evaluation"}, None),
        ("imaging-dataset", {"medical-imaging", "radiology", "pathology", "whole-slide-imaging",
                             "digital-pathology", "histopathology", "anatomography", "anatomy",
                             "neuromorpho", "morphology"}, None),
        ("clinical-dataset", {"ehr", "clinical", "icu", "patient", "cohort", "ecg", "eeg",
                              "waveform", "hirid", "mimic", "inspire", "picdb", "sicdb"}, None),
    ],
    "data-sources": [
        ("terminology", {"terminology", "ontology", "vocabulary", "snomed", "loinc", "icd"}, None),
        ("surveillance-feed", {"surveillance", "outbreak", "outbreak-surveillance", "adverse-event",
                               "pharmacovigilance", "alert", "infectious-disease", "epidemiology"}, None),
        ("research-database", {"biomedical-literature", "medline", "database", "bioactivity",
                               "citations", "literature"}, None),
        ("registry", {"registry", "trial", "clinical-trials", "clinicaltrials", "coverage-determination",
                      "individual-patient-data"}, None),
        ("open-data-portal", {"open-data", "portal", "api", "rest-api"}, None),
    ],
    "specs": [
        ("research-data-standard", {"cdisc", "analysis-datasets", "data-tabulation", "sdtm", "adam"}, None),
        ("interoperability-standard", {"fhir", "hl7", "dicom", "openehr", "interoperability", "ips"}, None),
        ("terminology", {"terminology", "ontology", "snomed", "loinc"}, None),
        ("quality-standard", {"iso", "quality", "conformance"}, None),
        ("data-governance", {"governance", "consent", "license", "odrl", "dcat"}, None),
    ],
    "catalogs": [
        ("catalog", set(), None),  # every catalogs entry is a catalog
    ],
    "ai-tooling": [],  # already uses a clean controlled vocab — keep the authored value
}

# Curator decisions for entries the rules cannot confidently classify.
CURATOR: dict[str, str] = {
    "synapse": "research-database",
    "pubmed": "research-database",
    "chembl": "research-database",
    "vivli": "registry",
    "cms-coverage": "registry",
    "uai-nexus-medvlm-medgrpo": "foundation-model",
    "tuh-eeg": "clinical-dataset",
    "nlmixr2": "pharmacometrics",
    "openonco": "clinical-system",
    "veil": "privacy-deid",
    "no-show": "clinical-system",  # deployed hospital-operations prediction tool
    "hirid": "clinical-dataset",
    "mimic-iii": "clinical-dataset",
    "mimic-iv-ed": "clinical-dataset",
    "mimic-iv-ext-cardiac": "clinical-dataset",
    "inspire": "clinical-dataset",
    "picdb": "clinical-dataset",
    "sicdb": "clinical-dataset",
    "bodyparts3d": "imaging-dataset",
    "neuromorpho": "imaging-dataset",
    "z-anatomy": "imaging-dataset",
    "admiral": "interoperability",
    "afni": "medical-imaging",
    "asreview": "research-platform",
    "autodock-vina": "bioinformatics-pipeline",
    "biogears": "research-platform",
    "bioimage-model-zoo": "research-platform",
    "brainbrowser": "medical-imaging",
    "brainrender": "medical-imaging",
    "brainstorm": "medical-imaging",
    "brian2": "research-platform",
    "camisim": "bioinformatics-pipeline",
    "cellxgene": "bioinformatics-pipeline",
    "chaste": "research-platform",
    "citationchaser": "research-platform",
    "cms-hte-patient-matching": "clinical-system",
    "colabfold": "bioinformatics-pipeline",
    "copasi": "bioinformatics-pipeline",
    "cytomine": "medical-imaging",
    "cytoscape": "bioinformatics-pipeline",
    "dagitty": "research-platform",
    "dcurves": "research-platform",
    "deepchem": "bioinformatics-pipeline",
    "eyemine": "research-platform",
    "fast": "medical-imaging",
    "febio": "research-platform",
    "galaxy": "bioinformatics-pipeline",
    "gnomad-browser": "bioinformatics-pipeline",
    "gtsummary": "research-platform",
    "hubmap-hra": "research-platform",
    "jamovi": "research-platform",
    "jasp": "research-platform",
    "k-wave-python": "medical-imaging",
    "lapy": "medical-imaging",
    "matrad": "medical-imaging",
    "medpy": "medical-imaging",
    "meshlab": "medical-imaging",
    "meta-r": "research-platform",
    "metafor": "research-platform",
    "mimic-code": "research-platform",
    "mne-python": "medical-imaging",
    "nest-simulator": "research-platform",
    "neuron": "research-platform",
    "neurovault": "medical-imaging",
    "opencor": "research-platform",
    "openice": "clinical-system",
    "openmm": "bioinformatics-pipeline",
    "openseadragon": "medical-imaging",
    "opensim": "research-platform",
    "osbv2": "research-platform",
    "papaya": "medical-imaging",
    "physicell": "research-platform",
    "pingouin": "research-platform",
    "plus-toolkit": "medical-imaging",
    "pmsampsize": "research-platform",
    "prisma2020": "research-platform",
    "pyradiomics": "medical-imaging",
    "ribodetector": "bioinformatics-pipeline",
    "robvis": "research-platform",
    "scib": "bioinformatics-pipeline",
    "siibra-explorer": "medical-imaging",
    "simnibs": "medical-imaging",
    "simpleitk": "medical-imaging",
    "slicermorph": "medical-imaging",
    "slicerrt": "medical-imaging",
    "sofa": "research-platform",
    "spm": "medical-imaging",
    "surf-ice": "medical-imaging",
    "tableone": "research-platform",
    "trackmate": "medical-imaging",
    "vcell": "research-platform",
    "vmtk": "medical-imaging",
    "webplotdigitizer": "research-platform",
    "yasa": "medical-imaging",
}


def _as_text(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, list):
        return " ".join(part for item in val if (part := _as_text(item)))
    if isinstance(val, dict):
        for key in ("@value", "name", "label", "identifier", "id"):
            if key in val and isinstance(val[key], str) and val[key].strip():
                return val[key].strip()
    return ""


def _extract_keywords(val: object) -> set[str]:
    if not val:
        return set()
    items = val if isinstance(val, list) else [val]
    out: set[str] = set()
    for item in items:
        text = _as_text(item).lower()
        if not text:
            continue
        out.add(text)
        normalized = re.sub(r"[\s_]+", "-", text).strip("-")
        if normalized:
            out.add(normalized)
    return out


def _infer_category(entry: dict, path: Path | None = None) -> str | None:
    raw_cat = _as_text(entry.get("mach:category")).lower()
    raw_cat = FOLDER_TO_CATEGORY.get(raw_cat, raw_cat)
    if raw_cat in RULES:
        return raw_cat
    if path is not None:
        for parent in path.parents:
            candidate = parent.name.lower()
            candidate = FOLDER_TO_CATEGORY.get(candidate, candidate)
            if candidate in RULES:
                return candidate
    return raw_cat or None


def load_allowed() -> dict[str, set[str]]:
    tax = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for c in tax.get("categories", []):
        out[c["id"]] = {fn["id"] for fn in c.get("functions", [])}
    return out


def classify(
    entry: dict,
    path: Path | None = None,
    fallback: str | None = None,
) -> tuple[str | None, str]:
    """Return (function, how).

    `how` in `rule:keyword|rule:spec|rule:text|catalog|existing|curator|fallback|unclassified`.
    """
    cat = _infer_category(entry, path)
    ident = _as_text(entry.get("identifier"))

    if cat == "ai-tooling":
        existing = _as_text(entry.get("mach:subcategory")) or None
        if existing:
            return existing, "existing"
        if fallback:
            return fallback, "fallback"
        return None, "unclassified"

    kws = _extract_keywords(entry.get("keywords"))
    specs = _as_text(entry.get("mach:supportsSpec")).lower()

    name_text = _as_text(entry.get("name"))
    desc_text = _as_text(entry.get("description"))
    text = f"{name_text} {desc_text}".lower().strip()
    text_tokens = set(re.findall(r"[a-z0-9][a-z0-9+-]*", text)) if text else set()

    def text_hits(triggers: set[str]) -> bool:
        if not text:
            return False
        for t in triggers:
            if "-" in t or " " in t:
                if t.replace("-", " ") in text or t in text:
                    return True
            elif t in text_tokens:
                return True
        return False

    for func, triggers, spec_sub in RULES.get(cat or "", []):
        if triggers and (kws & triggers):
            return func, "rule:keyword"
        if spec_sub and spec_sub in specs:
            return func, "rule:spec"
        if cat == "catalogs":
            return func, "catalog"

    if ident and ident in CURATOR:
        return CURATOR[ident], "curator"

    for func, triggers, _spec_sub in RULES.get(cat or "", []):
        if triggers and text_hits(triggers):
            return func, "rule:text"

    if fallback:
        return fallback, "fallback"

    return None, "unclassified"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="report only; write nothing")
    ap.add_argument(
        "--fallback",
        default=None,
        help="optional allowed function ID to assign when no rule or curator entry matches",
    )
    args = ap.parse_args()

    allowed = load_allowed()
    changed = 0
    unclassified: list[str] = []
    bad_value: list[str] = []
    counts = {
        "rule:keyword": 0,
        "rule:spec": 0,
        "rule:text": 0,
        "catalog": 0,
        "curator": 0,
        "existing": 0,
        "fallback": 0,
    }

    for path in sorted(ENTRIES_DIR.rglob("*.jsonld")):
        if path.name.startswith("_"):
            continue
        d = json.loads(path.read_text(encoding="utf-8"))
        func, how = classify(d, path, fallback=args.fallback)
        cat = _infer_category(d, path)
        label = _as_text(d.get("identifier")) or path.stem

        if func is None:
            unclassified.append(label)
            continue
        if cat in allowed and func not in allowed[cat]:
            bad_value.append(f"{label}: {cat}/{func} not in vocab")
            continue

        counts[how] = counts.get(how, 0) + 1
        if how == "existing":
            continue  # don't rewrite ai-tooling's authored value / lineage

        if d.get("mach:subcategory") != func or d.get("mach:subcategoryBy") != how:
            if not args.check:
                d["mach:subcategory"] = func
                d["mach:subcategoryBy"] = how
                path.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            changed += 1

    print(f"classified: {counts} | changed: {changed}")
    if unclassified:
        print(f"UNCLASSIFIED ({len(unclassified)}): {', '.join(unclassified)}")
    if bad_value:
        print("INVALID VALUES:")
        for b in bad_value:
            print(f"  {b}")

    if args.check and (unclassified or bad_value):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())