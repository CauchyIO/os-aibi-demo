"""
The deliverable of an agent run: a self-contained HTML report per finding and a digest per run.
Locally written to data/out/reports; a channel (email, a volume) carries it later.
"""

from __future__ import annotations

import html
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from bookdesk.api_types import Finding, Row
from bookdesk.fmt import format_decimal, locale_for
from bookdesk.profiles import PROFILES, ProfileKey, is_profile_key

CSS = """
:root { color-scheme: light; --ink: #1b1f24; --muted: #5d6670; --rule: #d9dde2; --paper: #fbfbf9; --act: #a2361f; --watch: #8a6a16; --info: #2b5a7a; }
* { box-sizing: border-box; }
body { margin: 0; font: 15px/1.5 "Avenir Next", "Segoe UI", system-ui, sans-serif; color: var(--ink); background: var(--paper); }
main { max-width: 860px; margin: 0 auto; padding: 48px 32px 64px; }
header { border-bottom: 2px solid var(--ink); padding-bottom: 16px; margin-bottom: 28px; }
.kicker { color: var(--muted); font-size: 13px; margin: 0 0 8px; }
h1 { font-size: 26px; line-height: 1.25; margin: 0 0 8px; font-weight: 600; letter-spacing: -0.01em; }
h2 { font-size: 15px; margin: 28px 0 8px; color: var(--muted); font-weight: 600; }
.sev { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; color: #fff; }
.sev-act { background: var(--act); } .sev-watch { background: var(--watch); } .sev-info { background: var(--info); }
p { margin: 0 0 12px; max-width: 70ch; }
.evidence { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px 24px; margin: 8px 0 4px; }
.evidence div { border-top: 1px solid var(--rule); padding-top: 8px; }
.evidence b { display: block; font-size: 20px; font-variant-numeric: tabular-nums; font-weight: 600; }
.evidence span { color: var(--muted); font-size: 13px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; margin-top: 8px; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--rule); white-space: nowrap; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
th { color: var(--muted); font-weight: 600; }
.proposal { border-left: 3px solid var(--ink); padding: 4px 0 4px 16px; margin: 8px 0 0; }
footer { margin-top: 36px; color: var(--muted); font-size: 12px; border-top: 1px solid var(--rule); padding-top: 12px; }
code { font-size: 12px; background: #eef0f2; padding: 1px 5px; border-radius: 3px; }
.digest li { margin: 0 0 10px; } .digest a { color: var(--ink); }
@media print { main { padding: 0; } }
"""


def esc(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True).replace("&#x27;", "&#39;")


def _is_num(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def fmt(v: object, locale: str) -> str:
    if isinstance(v, int | float) and not isinstance(v, bool):
        number = float(v)
        return format_decimal(number, locale) if number.is_integer() else format_decimal(number, locale, 0, 2)
    if isinstance(v, bool):
        return "yes" if v else "no"
    return "" if v is None else str(v)


def table(rows: list[Row], locale: str) -> str:
    if not rows:
        return ""
    cols = list(rows[0].keys())
    head = "".join(
        f'<th class="{"num" if _is_num(rows[0].get(c)) else ""}">{esc(c.replace("_", " "))}</th>' for c in cols
    )
    body = "".join(
        "<tr>"
        + "".join(f'<td class="{"num" if _is_num(r.get(c)) else ""}">{esc(fmt(r.get(c), locale))}</td>' for c in cols)
        + "</tr>"
        for r in rows[:25]
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _bank_name(profile: str) -> str:
    return PROFILES[profile].bank_name if is_profile_key(profile) else profile


def _currency(profile: str) -> str:
    return PROFILES[profile].currency if is_profile_key(profile) else "USD"


def render_finding(f: Finding) -> str:
    bank = _bank_name(f.profile)
    evidence_html = "".join(f"<div><b>{esc(e.value)}</b><span>{esc(e.label)}</span></div>" for e in f.evidence)
    rows_html = (
        f"<h2>Who and what, {min(len(f.rows), 25)} of {len(f.rows)} rows</h2>{table(f.rows, locale_for(_currency(f.profile)))}"
        if f.rows
        else ""
    )
    authored = (
        " The explanation and proposal were worded by the model from those figures; a guard rejects any rewrite that adds a number."
        if f.authored_by != "rules"
        else ""
    )
    keys = ", ".join(f"<code>{esc(q)}</code>" for q in f.query_keys)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{esc(f.title)}</title><style>{CSS}</style></head>
<body><main>
<header>
<p class="kicker">{esc(bank)} · {esc(f.agent_name)} · as of {esc(f.as_of_month or "latest")} · <span class="sev sev-{f.severity}">{f.severity}</span></p>
<h1>{esc(f.title)}</h1>
</header>
<h2>What happened</h2><p>{esc(f.explanation)}</p>
<h2>The numbers</h2>
<div class="evidence">{evidence_html}</div>
<h2>Proposed change</h2><p class="proposal">{esc(f.proposal)}</p>
{rows_html}
<footer>Produced {esc(f.detected_at)} by the {esc(f.agent_name)} agent from saved queries {keys}. Every number above reruns from those queries.{authored} Finding {esc(f.finding_id)}.</footer>
</main></body></html>"""


def render_digest(profile: ProfileKey, as_of: str, findings: list[Finding]) -> str:
    bank = PROFILES[profile].bank_name
    items = "".join(
        f'<li><span class="sev sev-{f.severity}">{f.severity}</span> <a href="{esc(f.report_path or "#")}">{esc(f.title)}</a><br>'
        f'<span style="color:var(--muted);font-size:13px">{esc(f.agent_name)}</span></li>'
        for f in findings
    )
    plural = "" if len(findings) == 1 else "s"
    produced = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{datetime.now(UTC).microsecond // 1000:03d}Z"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{esc(bank)} findings, {esc(as_of)}</title><style>{CSS}</style></head>
<body><main><header><p class="kicker">{esc(bank)} · agent digest · as of {esc(as_of)}</p><h1>{len(findings)} new finding{plural} for {esc(bank)}</h1></header>
<ol class="digest">{items}</ol>
<footer>Produced {esc(produced)}. Each finding links to its own report with the numbers and the proposed change.</footer></main></body></html>"""


def write_finding_report(reports_dir: Path, f: Finding) -> str:
    directory = reports_dir / f.profile
    directory.mkdir(parents=True, exist_ok=True)
    month = re.sub(r"[^0-9a-z-]", "", f.as_of_month or "latest", flags=re.IGNORECASE)
    file = f"{f.agent_key}-{month}-{f.finding_id[:8]}.html"
    (directory / file).write_text(render_finding(f), encoding="utf-8")
    return f"/reports/{f.profile}/{file}"


def write_digest_report(reports_dir: Path, profile: ProfileKey, as_of: str, findings: list[Finding]) -> str:
    directory = reports_dir / profile
    directory.mkdir(parents=True, exist_ok=True)
    file = f"digest-{as_of}-{int(time.time() * 1000)}.html"
    (directory / file).write_text(render_digest(profile, as_of, findings), encoding="utf-8")
    return f"/reports/{profile}/{file}"
