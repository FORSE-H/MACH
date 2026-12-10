#!/usr/bin/env python3
"""generate_sources.py — build sources.html from the live harvest.

The provenance page: every outside service MACH reads, with the number of facts
each one contributed. Like generate_taxonomy.py, the WHOLE page is rebuilt from
data/signals.json on every CI run, so a count on it is the harvest's own record
and can never drift from the catalogue or be typed by hand.

MACH's own computed fields (the deterministic scorer and the repo-health banding)
are deliberately NOT listed here: this page answers "which outside services did
we ask", and a value MACH computed itself has no outside source to name. They are
described in the note at the foot of the page instead, so the omission is stated
rather than silent.
"""
from __future__ import annotations

import html
import json
from datetime import date, datetime, timezone
from pathlib import Path

SIGNALS_PATH = Path("data/signals.json")
OUT_HTML = Path("sources.html")

# Source ids MACH computes itself rather than fetching. Excluded from the grid
# and from the headline total; counted separately for the foot-note so the
# arithmetic on the page is honest about what was left out.
COMPUTED_IDS = {"mach_scorer", "mach_health"}

# Display name, documentation URL, and what the service is asked for. Keyed by
# the source_id the harvester stamps on each fact, so a source that stops being
# used simply stops appearing, and a new one shows up with its raw id (ugly, but
# never wrong) until it is described here.
SOURCE_INFO = {
    "github_api": ("GitHub", "https://docs.github.com/en/rest",
                   "Repository activity, licence, languages, releases."),
    "gitlab_api": ("GitLab", "https://docs.gitlab.com/ee/api/",
                   "The same repository signals, for projects hosted on GitLab."),
    "codeberg_api": ("Codeberg", "https://codeberg.org/api/swagger",
                     "Repository signals for Codeberg and other Gitea forges."),
    "bitbucket_api": ("Bitbucket", "https://developer.atlassian.com/cloud/bitbucket/rest/",
                      "Repository signals for projects hosted on Bitbucket."),
    "huggingface": ("Hugging Face", "https://huggingface.co/docs/hub/api",
                    "Model and dataset downloads, weights licences."),
    "openalex": ("OpenAlex", "https://openalex.org/",
                 "Citation counts and publication metadata, looked up by DOI."),
    "openssf": ("OpenSSF Scorecard", "https://securityscorecards.dev/",
                "Development-security posture. Displayed, never scored."),
    "osv": ("OSV", "https://osv.dev/",
            "Known published advisories affecting a project's discovered packages."),
    "pypi": ("PyPI", "https://warehouse.pypa.io/api-reference/",
             "Python package downloads, verified against the entry's own repository."),
    "npm": ("npm", "https://docs.npmjs.com/",
            "JavaScript package presence and downloads."),
    "conda": ("conda-forge", "https://anaconda.org/conda-forge",
              "conda package presence."),
    "cran": ("CRAN", "https://cran.r-project.org/",
             "R package presence."),
    "discovery": ("Repository files", None,
                  "Package names and DOIs read out of pyproject.toml, package.json, "
                  "CITATION.cff and the README."),
    "github_api+license_text": ("GitHub + licence text", "https://docs.github.com/en/rest",
                                "Licence identified by reading the LICENSE file where the forge "
                                "reports none, which is how open-hardware licences such as "
                                "CERN-OHL and TAPR are caught."),
}


def esc(s) -> str:
    return html.escape(str(s)) if s is not None else ""


def load_counts():
    """Tally facts per source_id from the live harvest.

    Returns (external rows busiest-first, external total, computed total,
    entry count, harvest timestamp). Every number here is counted, never
    declared, so the page cannot claim a source the harvest no longer uses.
    """
    if not SIGNALS_PATH.exists():
        return [], 0, 0, 0, None
    data = json.loads(SIGNALS_PATH.read_text(encoding="utf-8"))

    counts: dict[str, int] = {}
    for entry in data.get("entries", []):
        for fact in entry.get("facts") or []:
            sid = fact.get("source_id")
            if sid:
                counts[sid] = counts.get(sid, 0) + 1

    computed = sum(n for sid, n in counts.items() if sid in COMPUTED_IDS)
    rows = []
    for sid, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        if sid in COMPUTED_IDS:
            continue
        name, url, blurb = SOURCE_INFO.get(sid, (sid, None, ""))
        rows.append((name, url, blurb, n))

    external = sum(n for sid, n in counts.items() if sid not in COMPUTED_IDS)
    return rows, external, computed, len(data.get("entries", [])), data.get("generated_at")


def _harvest_date(stamp) -> str:
    """The harvest timestamp as a plain date, or a dash if absent/unparseable."""
    if not stamp:
        return "—"
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(
            timezone.utc).strftime("%-d %B %Y")
    except (ValueError, TypeError):
        try:  # %-d is not portable to Windows
            return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(
                timezone.utc).strftime("%d %B %Y").lstrip("0")
        except (ValueError, TypeError):
            return "—"


def build(rows, external, computed, n_entries, generated_at) -> str:
    if rows:
        cards = "\n".join(
            f"""    <div class="src">
      <div class="n">{n:,} facts</div>
      {f'<a class="nm" href="{esc(url)}" target="_blank" rel="noopener">{esc(name)}</a>'
             if url else f'<span class="nm">{esc(name)}</span>'}
      <p class="bl">{esc(blurb)}</p>
    </div>"""
            for name, url, blurb, n in rows
        )
    else:
        cards = '    <p class="bl">No harvested signals available yet.</p>'

    today = date.today().strftime("%B %Y")
    harvested = _harvest_date(generated_at)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>MACH — Where the facts come from</title>
<meta name="description" content="Every harvested value in the MACH catalogue names the outside service it came from. {external:,} facts from {len(rows)} sources.">
<style>
  :root {{
    --bg:#f7f9f8; --surface:#fff; --ink:#11201b; --muted:#5a6b64; --line:#dde6e2;
    --teal:#0f6e56; --teal-bright:#1d9e75; --teal-tint:#e4f3ee;
    --display:'Fraunces',Georgia,serif; --body:'Inter',-apple-system,'Segoe UI',system-ui,sans-serif; --mono:'DM Mono',ui-monospace,monospace;
  }}
  @media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{
    --bg:#0e1613;--surface:#142019;--ink:#e7efea;--muted:#9db3aa;--line:#25352d;
    --teal:#4fc3a1;--teal-bright:#6fd9ba;--teal-tint:#15271f;color-scheme:dark;}}}}
  :root[data-theme="dark"]{{
    --bg:#0e1613;--surface:#142019;--ink:#e7efea;--muted:#9db3aa;--line:#25352d;
    --teal:#4fc3a1;--teal-bright:#6fd9ba;--teal-tint:#15271f;color-scheme:dark;}}
  * {{ box-sizing:border-box; }}
  body {{ background:var(--bg); color:var(--ink); font-family:var(--body); line-height:1.5; margin:0; }}
  .wrap {{ max-width:900px; margin:0 auto; padding:32px 16px 56px; }}
  header {{ border-bottom:3px solid var(--teal); padding-bottom:16px; margin-bottom:8px; }}
  h1 {{ font-family:var(--display); font-weight:600; font-size:2rem; margin:0; letter-spacing:-0.01em; }}
  h1 span {{ color:var(--teal); }}
  .sub {{ color:var(--muted); font-size:0.9rem; margin-top:4px; }}
  .lede {{ color:var(--muted); font-size:0.92rem; max-width:72ch; margin:16px 0 20px; }}
  .lede b {{ color:var(--ink); }}
  .prov {{ background:var(--teal-tint); border:1px solid var(--line); border-radius:10px; padding:12px 16px; font-size:0.86rem; margin:14px 0 26px; }}
  .prov b {{ color:var(--teal); }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:12px; }}
  .src {{ background:var(--surface); border:1px solid var(--line); border-top:3px solid var(--teal); border-radius:10px; padding:12px 14px; min-width:0; }}
  .src .n {{ font-family:var(--mono); font-size:0.64rem; text-transform:uppercase; letter-spacing:0.08em; color:var(--teal); font-weight:700; }}
  .src .nm {{ display:block; margin-top:2px; font-family:var(--display); font-size:1rem; font-weight:600; color:var(--ink); text-decoration:none; }}
  .src a.nm:hover {{ color:var(--teal); text-decoration:underline; }}
  .src .bl {{ color:var(--muted); font-size:0.78rem; line-height:1.45; margin:6px 0 0; }}
  h2 {{ font-family:var(--display); font-weight:600; font-size:1.35rem; margin:34px 0 2px; }}
  .cd {{ color:var(--muted); font-size:0.85rem; margin:0 0 12px; max-width:72ch; }}
  footer {{ margin-top:40px; padding-top:16px; border-top:1px solid var(--line); font-size:0.78rem; color:var(--muted); }}
  footer a {{ color:var(--teal); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Where the <span>facts</span> come from</h1>
    <div class="sub">{external:,} harvested facts · {len(rows)} sources · last harvest {esc(harvested)}</div>
  </header>

  <p class="lede">Curation is editorial; the signals are harvested. Each harvested fact
  carries the service it came from and whether that fetch succeeded, so <b>a number on this
  site can always be traced back to who said it</b>. A failed lookup is recorded as a
  failure rather than quietly dropped.</p>

  <div class="prov">
    Counts are regenerated from <code>data/signals.json</code> at every build, so this list
    is <b>the harvest's own record</b> rather than a hand-written claim. Security and
    citation signals are shown for context and <b>never</b> feed the Adopt / Assess /
    Caution judgement.
  </div>

  <div class="grid">
{cards}
  </div>

  <h2>What MACH computes itself</h2>
  <p class="cd">Two further fields carry no outside source, because MACH derives them
  from the signals above rather than fetching them: the deterministic
  <b>Adopt / Assess / Caution</b> judgement, and the <b>repository-health</b> banding
  computed from maintenance signals. Together they account for a further
  {computed:,} recorded values, which are excluded from the {external:,} above so that
  every figure on this page names an outside service. How the judgement is derived is
  published, so it is auditable rather than opinion.</p>

  <footer>
    MACH — Machine-Actionable Catalog for Healthcare · provenance derived from
    {n_entries:,} entries, regenerated in CI · {today} ·
    <a href="index.html">machcatalog.org</a> · <a href="taxonomy.html">Taxonomy</a>
  </footer>
</div>
<script data-goatcounter="https://machcatalog.goatcounter.com/count"
        async src="//gc.zgo.at/count.js"></script>
</body>
</html>
"""


def main() -> int:
    rows, external, computed, n_entries, generated_at = load_counts()
    OUT_HTML.write_text(build(rows, external, computed, n_entries, generated_at),
                        encoding="utf-8")
    print(f"Wrote {OUT_HTML} — {external:,} facts from {len(rows)} sources "
          f"({computed:,} MACH-computed values excluded)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
