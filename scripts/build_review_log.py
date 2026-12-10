#!/usr/bin/env python3
"""build_review_log.py — one durable, reviewable log of everything that did not resolve.

WHY THIS EXISTS
---------------
MACH already detects plenty of broken and unresolved things: the harvest records a
per-fact ``fetch_status``, ``reconcile.py`` finds entries with no signal, and
``check_urls.py`` finds dead links. But each of those reports to a CI run log, and a
run log ages out. There has never been a place to answer "what was broken last
month, and is it still broken?"

This writes that place: a single Markdown file (plus an optional JSON twin for
tooling) that lists only the things a human may need to act on, so it can be read
in a couple of minutes rather than skimmed from a 2,500-line CI log.

THE CENTRAL DISTINCTION: a failure is not an absence
----------------------------------------------------
The harvest's most common status by far is ``not_found`` -- in a recent run, 2,520
of them. Almost all are honest negatives: a tool with no conda package *should*
report ``discovered_conda: not_found``. Listing those as problems would bury the
dozen entries that genuinely need attention.

So findings are split by whether a human can act on them:

  ACTIONABLE  - the harvest could not trust the answer (``rate_limited``, ``error``,
                an HTTP status such as 401/403/5xx). The value is missing because the
                lookup failed, not because the thing is absent, so the entry is
                showing stale or blank data for no good reason.
              - an entry that has no signal record at all.
              - a signal with no entry file (an orphan).
              - a dead link, when a link report is supplied.

  INFORMATIONAL - ``not_found`` totals, summarised per source and field rather than
                listed per entry. Useful as a trend (a sudden jump means a source
                changed its API), useless as a worklist.

WHAT THIS IS NOT
----------------
It is not a gate. It never fails a build and never blocks a deploy -- the existing
validate/reconcile gates do that job. This is a record to review, so writing it must
never be a reason a deploy does not happen.

USAGE
-----
    python scripts/build_review_log.py                         # write docs/review-log.md
    python scripts/build_review_log.py --json docs/review-log.json
    python scripts/build_review_log.py --links-report url-report.md

Exit code is always 0 unless its own inputs are unreadable, because a review log
that fails CI defeats its purpose.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRIES = ROOT / "entries"
SIGNALS = ROOT / "data" / "signals.json"
DEFAULT_OUT = ROOT / "docs" / "review-log.md"

# Statuses that mean "we could not trust the answer", as opposed to not_found,
# which is an honest negative. Anything that is not 'ok' and not 'not_found' is
# treated as actionable, so a new status string shows up rather than being
# silently swallowed.
_HONEST = {"ok", "not_found"}


def _rel(p: Path) -> str:
    """Path relative to the repo root for display, falling back to the path as
    given. A path passed on the command line may be relative or outside ROOT, and
    a cosmetic print must never be the thing that fails the run."""
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def load_signals(path: Path) -> dict:
    """Load signals.json. Returns an empty shell when absent or unreadable, so the
    log still builds (and says so) rather than crashing the caller."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"_error": f"{path.relative_to(ROOT)} not found", "entries": []}
    except (OSError, ValueError) as exc:
        return {"_error": f"{path.relative_to(ROOT)} unreadable: {exc}", "entries": []}


def load_entry_ids(entries_dir: Path) -> tuple[set[str], list[str]]:
    """Identifiers of every curated entry, plus any files that could not be read.

    Deliberately does not reuse generate_entry_pages.load_entries(): that swallows
    bad JSON, which is right for rendering and wrong for a log whose job is to
    surface exactly that.
    """
    ids: set[str] = set()
    broken: list[str] = []
    for p in sorted(entries_dir.rglob("*.jsonld")):
        if p.name.startswith("_"):
            continue
        rel = p.relative_to(ROOT).as_posix()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            broken.append(f"{rel}: {exc}")
            continue
        ident = data.get("identifier")
        if not isinstance(ident, str) or not ident.strip():
            broken.append(f"{rel}: missing or non-string 'identifier'")
            continue
        ids.add(ident)
    return ids, broken


def collect(signals: dict, entry_ids: set[str]) -> dict:
    """Walk the harvest output and bucket everything worth reviewing."""
    entries = signals.get("entries") or []

    failures: list[dict] = []          # per-entry lookups that could not be trusted
    absence = Counter()                # (source, field) -> count of not_found
    unscored: list[str] = []
    signal_ids: set[str] = set()

    for e in entries:
        ident = e.get("identifier")
        if isinstance(ident, str):
            signal_ids.add(ident)
        if not e.get("scored"):
            unscored.append(ident or "(no identifier)")
        for f in e.get("facts") or []:
            status = f.get("fetch_status")
            if status in _HONEST:
                if status == "not_found":
                    absence[(f.get("source_id") or "?", f.get("field_name") or "?")] += 1
                continue
            failures.append(
                {
                    "identifier": ident or "(no identifier)",
                    "field": f.get("field_name") or "?",
                    "source": f.get("source_id") or "?",
                    "status": status or "?",
                }
            )

    missing_signal = sorted(entry_ids - signal_ids)
    orphan_signal = sorted(signal_ids - entry_ids)

    return {
        "generated_at": signals.get("generated_at"),
        "entry_count": signals.get("entry_count"),
        "failures": failures,
        "absence": absence,
        "unscored": sorted(unscored),
        "missing_signal": missing_signal,
        "orphan_signal": orphan_signal,
    }


def _demote_headings(markdown: str, below: int) -> str:
    """Push an embedded report's headings beneath the section that contains it.

    A report written to stand alone starts at ``#``. Pasted verbatim under an
    ``###`` section that produces an H1 inside an H3, and the report's own
    ``##`` headings then read as siblings of the review log's top-level
    sections rather than as part of this one, so the document outline and any
    generated table of contents come out wrong.

    Fenced code blocks are left alone: a ``#`` there is a comment or a shell
    prompt, not a heading.
    """
    out, in_fence = [], False
    for line in markdown.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            out.append(line)
            continue
        m = re.match(r"^(#{1,6})(\s+)(.*)$", line) if not in_fence else None
        if m:
            # Cap at H6, the deepest level Markdown defines.
            level = min(len(m.group(1)) + below, 6)
            out.append("#" * level + m.group(2) + m.group(3))
        else:
            out.append(line)
    return "\n".join(out)


def _table(rows: list[tuple[str, ...]], headers: tuple[str, ...]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return out


def render(data: dict, broken_files: list[str], links_report: str | None,
           dois_report: str | None = None) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    harvested = data.get("generated_at") or "unknown"
    L: list[str] = []

    L.append("# Review log")
    L.append("")
    L.append(
        "Everything the pipeline could not resolve, in one place. Regenerated by "
        "`scripts/build_review_log.py`; do not edit by hand."
    )
    L.append("")
    L.append(f"- **Built:** {now}")
    L.append(f"- **Harvest read:** {harvested}")
    L.append(f"- **Entries in signals:** {data.get('entry_count')}")
    L.append("")
    L.append(
        "A failure is not an absence. A tool with no conda package honestly reports "
        "`not_found`, which is data, not a defect. Only lookups that could not be "
        "trusted, and structural gaps, are listed as action items below; `not_found` "
        "totals are summarised at the end as a trend line."
    )
    L.append("")

    failures = data["failures"]
    actionable = (
        len(failures)
        + len(data["missing_signal"])
        + len(data["orphan_signal"])
        + len(broken_files)
    )
    L.append(f"## Action items ({actionable})")
    L.append("")
    if actionable == 0:
        L.append("Nothing outstanding. Every lookup either succeeded or honestly reported absence.")
        L.append("")

    if broken_files:
        L.append(f"### Unreadable entry files ({len(broken_files)})")
        L.append("")
        L.append("These block nothing here, but `validate.yml` will fail on them.")
        L.append("")
        for b in broken_files:
            L.append(f"- `{b}`")
        L.append("")

    if failures:
        L.append(f"### Untrusted lookups ({len(failures)})")
        L.append("")
        L.append(
            "The source could not be read, so the value is blank or stale for a reason "
            "that has nothing to do with the project. A rate limit usually clears on the "
            "next harvest; an auth status (401/403) normally needs a credential fixed."
        )
        L.append("")
        by_status = Counter(f"{f['source']} / {f['status']}" for f in failures)
        L.extend(
            _table(
                [(k, str(v)) for k, v in by_status.most_common()],
                ("Source / status", "Count"),
            )
        )
        L.append("")
        L.append("<details><summary>Affected entries</summary>")
        L.append("")
        L.extend(
            _table(
                [
                    (f["identifier"], f["field"], f["source"], f["status"])
                    for f in sorted(failures, key=lambda x: (x["source"], x["identifier"]))
                ],
                ("Entry", "Field", "Source", "Status"),
            )
        )
        L.append("")
        L.append("</details>")
        L.append("")

    if data["missing_signal"]:
        L.append(f"### Entries with no signal record ({len(data['missing_signal'])})")
        L.append("")
        L.append(
            "A curated entry the harvest never produced a record for. Usually a seed "
            "that has not been harvested yet; persistent ones mean the seed and the "
            "entry file disagree on `identifier`."
        )
        L.append("")
        for i in data["missing_signal"]:
            L.append(f"- `{i}`")
        L.append("")

    if data["orphan_signal"]:
        L.append(f"### Signals with no entry file ({len(data['orphan_signal'])})")
        L.append("")
        L.append("A harvested seed with no curated entry: either the entry PR is still to come, or the seed should be retired.")
        L.append("")
        for i in data["orphan_signal"]:
            L.append(f"- `{i}`")
        L.append("")

    if links_report:
        L.append("### Dead links")
        L.append("")
        L.append(links_report.strip())
        L.append("")

    if dois_report:
        # Kept with the action items, not the informational tail: a DOI that
        # resolves to nothing is a citation the catalogue cannot support, and
        # unlike a dead link it cannot be spotted by eye -- a fabricated
        # identifier is indistinguishable from a real one until resolved.
        L.append("### Unresolvable DOIs")
        L.append("")
        L.append(_demote_headings(dois_report.strip(), below=3))
        L.append("")

    # ---- informational ----
    L.append("## Not scored")
    L.append("")
    unscored = data["unscored"]
    L.append(
        f"{len(unscored)} entries carry no deterministic judgement, because no "
        "harvestable repository signal was found. This is expected for specs, "
        "datasets and data sources, and is shown on the site as \"not scored\" "
        "rather than hidden."
    )
    L.append("")
    if unscored:
        L.append("<details><summary>Entries</summary>")
        L.append("")
        L.append(", ".join(f"`{i}`" for i in unscored))
        L.append("")
        L.append("</details>")
        L.append("")

    L.append("## Honest absences (trend)")
    L.append("")
    total = sum(data["absence"].values())
    L.append(
        f"{total} `not_found` results across all sources. Not a worklist: watch for a "
        "sudden jump in one row, which usually means that source changed its API."
    )
    L.append("")
    by_source = defaultdict(int)
    for (src, _field), n in data["absence"].items():
        by_source[src] += n
    L.extend(
        _table(
            [(s, str(n)) for s, n in sorted(by_source.items(), key=lambda kv: -kv[1])],
            ("Source", "`not_found`"),
        )
    )
    L.append("")
    return "\n".join(L) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", default=str(DEFAULT_OUT), help="Markdown file to write")
    p.add_argument("--json", dest="json_out", help="also write a JSON twin for tooling")
    p.add_argument(
        "--links-report",
        help="a markdown report from check_urls.py --output, folded in as the dead-links section",
    )
    p.add_argument(
        "--dois-report",
        help="a markdown report from check_dois.py --output, folded in as the unresolvable-DOIs section",
    )
    args = p.parse_args()

    signals = load_signals(SIGNALS)
    entry_ids, broken_files = load_entry_ids(ENTRIES)
    data = collect(signals, entry_ids)

    links = None
    if args.links_report:
        try:
            links = Path(args.links_report).read_text(encoding="utf-8")
        except OSError as exc:
            links = f"_Link report could not be read: {exc}_"

    dois = None
    if args.dois_report:
        try:
            dois = Path(args.dois_report).read_text(encoding="utf-8")
        except OSError as exc:
            # Say so in the log rather than omitting the section silently: a
            # missing section reads as "nothing wrong", which is the opposite
            # of what an unreadable report means.
            dois = f"_DOI report could not be read: {exc}_"

    body = render(data, broken_files, links, dois)

    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: could not write {out}: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {_rel(out)}")

    if args.json_out:
        payload = {
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "harvest_generated_at": data["generated_at"],
            "untrusted_lookups": data["failures"],
            "entries_missing_signal": data["missing_signal"],
            "orphan_signals": data["orphan_signal"],
            "unreadable_entry_files": broken_files,
            "not_scored": data["unscored"],
            "not_found_by_source_field": [
                {"source": s, "field": f, "count": n} for (s, f), n in data["absence"].most_common()
            ],
        }
        jp = Path(args.json_out)
        try:
            jp.parent.mkdir(parents=True, exist_ok=True)
            jp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"ERROR: could not write {jp}: {exc}", file=sys.stderr)
            return 1
        print(f"wrote {_rel(jp)}")

    actionable = (
        len(data["failures"])
        + len(data["missing_signal"])
        + len(data["orphan_signal"])
        + len(broken_files)
    )
    print(f"{actionable} action item(s); {len(data['unscored'])} not scored")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
