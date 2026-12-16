"""
The daily OKR mail of one bank (CAU-2155): every domain of the bank's `okr.yaml` (`src/apps/<bank>/`) evaluated by
`evaluate_domain` (the formula and the rule the configuration carries, nothing of its own), a
paragraph per domain from the shared narrator under the number guard, and two HTML documents: the
mail body (per domain the narrative, the key results as a table, the impediments and the link to
the domain's OKR page) and the full report attached to it (the same plus the objective, the rule,
how each key result is measured and read, and its caveats).

Every figure is written by `bookdesk.okr.present`, the Python twin of the OKR page's formatter, so
the mail and the page show the same strings for the same as-of month. The HTML is for mail clients:
tables for layout, every style inline, a 640-pixel column, system fonts, solid colours from the
bank's tokens in its `ui/skin.css`, no image, no script, no external resource
(`docs/research/claude-dashboards-and-frontend.md` § HTML for email).
"""

from __future__ import annotations

import html
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from bookdesk.adapters.graph_mail import SENDER
from bookdesk.agents.narrator import Narrator
from bookdesk.okr.evaluate import RunQuery, evaluate_domain
from bookdesk.okr.present import (
    STATUS_TEXT,
    counts_sentence,
    date_label,
    format_unit,
    headline_text,
    month_label,
    rule_sentence,
)
from bookdesk.okr.schema import OkrConfig
from bookdesk.profiles import PROFILES, BankProfile, ProfileKey

Result = Mapping[str, Any]


@dataclass(frozen=True)
class Palette:
    """The mail's look: the bank's `report.style` in its OKR configuration and its brand's primary as the accent."""

    paper: str
    ink: str
    muted: str
    rule: str
    band: str
    accent: str
    heading_font: str
    body_font: str


SYSTEM_FONTS = "'Segoe UI', 'Helvetica Neue', Arial, sans-serif"


def palette_of(config: OkrConfig) -> Palette:
    """The bank's declared style; a configuration without a report block gets plain ink on white."""
    accent = PROFILES[config.bank].brand.primary
    style = config.report.style if config.report else None
    if style is None:
        return Palette("#ffffff", "#1a1a1a", "#6d6d6d", "#e5e5e5", "#f5f5f5", accent, SYSTEM_FONTS, SYSTEM_FONTS)
    return Palette(
        paper=style.paper,
        ink=style.ink,
        muted=style.muted,
        rule=style.rule,
        band=style.band,
        accent=accent,
        heading_font=style.heading_font,
        body_font=style.body_font,
    )


# --success, --warning (with its foreground) and --destructive of index.css, converted from oklch; at the baseline
# (nothing judged yet) an information blue apart from the banks' primaries, not measured a neutral grey (CAU-2214)
STATUS_COLOURS = {
    "on_track": ("#1e7546", "#ffffff"),
    "behind": ("#bb7400", "#1f1306"),
    "breached": ("#af2b25", "#ffffff"),
    "at_baseline": ("#2f6690", "#ffffff"),
    "unknown": ("#63666a", "#ffffff"),
}

# the summary lists a domain's key results worst first (CAU-2214)
SUMMARY_ORDER = ("breached", "behind", "unknown", "at_baseline", "on_track")


@dataclass(frozen=True)
class DomainSection:
    """One domain of the mail: the evaluated result, its figures and context as the model saw them, and the paragraph."""

    result: Result
    link: str
    figures: str
    context: str
    narrative: str
    authored_by: str
    rules_reason: str = ""


@dataclass(frozen=True)
class OkrMail:
    """What one bank's mail carries; `html` is the body, `attachment` the full report."""

    profile: ProfileKey
    subject: str
    recipients: list[str]
    as_of: str
    sections: list[DomainSection]
    html: str
    attachment: tuple[str, bytes]
    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    notes: list[str] = field(default_factory=list)


def next_target(kr: Result) -> Mapping[str, Any]:
    """The first target at or after the as-of month (the one the status heads for now), else the last."""
    ordered = sorted(kr["targets"], key=lambda t: t["horizon"])
    return next((t for t in ordered if t["horizon"] >= kr["as_of"]), ordered[-1])


def judged_line(bank: BankProfile, kr: Result) -> str:
    """The monthly values the rule judged, when it judges more than one month: 'Jul 2026 1,05, Aug 2026 2,74, …'."""
    judged = kr.get("judged") or []
    if len(judged) < 2:
        return ""
    return ", ".join(
        f"{month_label(j['month'])} {format_unit(bank, str(kr['unit']), j.get('value'), kr.get('digits'))}"
        for j in judged
    )


def figure_line(bank: BankProfile, kr: Result) -> str:
    """One key result's figures, written as the page writes them; these are the only numbers the narrative may use."""

    def v(x: float | None) -> str:
        return format_unit(bank, str(kr["unit"]), x, kr.get("digits"))

    rule = kr["status_rule"]
    if rule["kind"] == "glide":
        judged = kr.get("judged") or []
        line = judged[-1].get("expected") if judged else None
        thresholds = f"the line to the targets {v(line)} now, breached more than {v(rule.get('tolerance'))} from it"
    else:
        thresholds = f"on track at {v(rule.get('on_track_at'))}, breached at {v(rule.get('breached_at'))}"
    targets = ", ".join(
        f"{v(t['value'])} by {month_label(t['horizon'])}" for t in sorted(kr["targets"], key=lambda t: t["horizon"])
    )
    better = "higher is better" if kr["direction"] == "higher" else "lower is better"
    judged = judged_line(bank, kr)
    over = f"; judged over {judged}" if judged else ""
    frozen = "; judged on frozen inputs" if kr.get("stale_inputs") else ""
    first = "; first reading, no earlier value" if kr["baseline"]["as_of"] >= kr["as_of"] else ""
    return (
        f"{str(kr['key']).upper()} {kr['title']}: now {v(kr.get('value'))} ({month_label(kr['as_of'])}){over}; "
        f"baseline {v(kr['baseline']['value'])} ({month_label(kr['baseline']['as_of'])}); {thresholds}; "
        f"targets {targets}; status {STATUS_TEXT[kr['status']]}{frozen}{first}; {better}"
    )


def figures_block(bank: BankProfile, result: Result) -> str:
    lines = [
        f"Domain: {result['title']} ({bank.bank_name}, judged as of {month_label(result['as_of'])})",
        f"Status: {counts_sentence(bank, result['key_results'])}",
    ]
    lines += [figure_line(bank, kr) for kr in result["key_results"]]
    return "\n".join(lines)


def context_block(result: Result) -> str:
    """The objective, the impediments and per key result how it is measured, how to read it and its caveats."""
    parts = [f"Objective: {result['objective']}", "Impediments:"]
    parts += [f"- {i}" for i in result["impediments"]]
    for kr in result["key_results"]:
        parts.append(f"{str(kr['key']).upper()} {kr['title']}")
        parts.append(f"  How it is measured: {kr['how_measured']}")
        parts.append(f"  How to read it: {kr['how_to_read']}")
        if kr.get("stale_inputs"):
            parts.append(f"  Judged on frozen inputs: {kr['stale_inputs']}")
        parts += [f"  Caveat: {c}" for c in kr.get("caveats", [])]
        if kr.get("error"):
            parts.append(f"  Not measured: {kr['error']}")
    return "\n".join(parts)


def rules_narrative(bank: BankProfile, result: Result) -> str:
    """The paragraph when the model is off, fails or invents: the counts and the key results that need a look."""
    krs = result["key_results"]
    sentences = [counts_sentence(bank, krs) + "."]
    for status, word in (("breached", "Breached"), ("behind", "Behind"), ("unknown", "Not measured")):
        titles = [str(kr["title"]) for kr in krs if kr["status"] == status]
        if titles:
            sentences.append(f"{word}: {'; '.join(titles)}.")
    if len(sentences) == 1:
        sentences.append("Nothing is breached or behind.")
    return " ".join(sentences)


def build_report(
    config: OkrConfig,
    run: RunQuery,
    narrator: Narrator,
    *,
    today: date,
    as_of: str | None = None,
    recipients: Sequence[str] | None = None,
    progress: Callable[[str], None] | None = None,
) -> OkrMail:
    """Evaluate every domain of the bank, narrate each, and render the body and the attachment."""
    profile: ProfileKey = config.bank
    bank = PROFILES[profile]
    report = config.report
    month = as_of or bank.window_to
    to = [a.strip() for a in (recipients or (report.recipients if report else [])) if a.strip()]
    if not to:
        raise ValueError(f"No recipients: pass --to or list them under report.recipients in {profile}.yaml")
    app_url = (report.app_url if report else "").rstrip("/")
    sections: list[DomainSection] = []
    for domain in config.domains:
        result = evaluate_domain(config, domain, month, run)
        figures = figures_block(bank, result)
        context = context_block(result)
        written = narrator.narrate_okr_domain(profile, domain.title, figures, context)
        sections.append(
            DomainSection(
                result=result,
                link=f"{app_url}/okr/{domain.domain}" if app_url else "",
                figures=figures,
                context=context,
                narrative=written or rules_narrative(bank, result),
                authored_by=narrator.authored_by if written else "rules",
                rules_reason="" if written else narrator.okr_rejection,
            )
        )
        if progress:
            statuses = ", ".join(f"{kr['key']} {kr['status']}" for kr in result["key_results"])
            progress(f"{domain.domain}: {statuses}; narrative by {sections[-1].authored_by}")
    day = date_label(today.isoformat(), bank)
    subject = f"{bank.bank_name} OKR summary, {day}"
    look = palette_of(config)
    body = render_html(profile, look, subject, day, month, sections, full=False)
    full = render_html(profile, look, subject, day, month, sections, full=True)
    return OkrMail(
        profile=profile,
        subject=subject,
        recipients=to,
        as_of=month,
        sections=sections,
        html=body,
        attachment=(f"{profile}-okr-summary-{today.isoformat()}.html", full.encode("utf-8")),
        model=narrator.authored_by,
        calls=narrator.calls,
        input_tokens=narrator.input_tokens,
        output_tokens=narrator.output_tokens,
    )


# --------------------------------------------------------------------------------------------
# HTML for mail clients


# the Baseline column folds away under 480 px where the client honours the head's media query (Gmail, Apple Mail, Outlook web)
_HIDE_NARROW = ' class="bd-hide"'


def _e(text: object) -> str:
    return html.escape(str(text), quote=True)


def status_pill(status: str, p: Palette) -> str:
    """The OKR page's status badge as a mail-safe span: its words and its success, warning and destructive colours."""
    word = STATUS_TEXT[status]
    if status in STATUS_COLOURS:
        bg, fg = STATUS_COLOURS[status]
        style = f"background:{bg};color:{fg};border:1px solid {bg};"
    else:
        style = f"background:#ffffff;color:{p.ink};border:1px solid {p.rule};"
    return (
        f'<span style="display:inline-block;{style}border-radius:10px;padding:1px 8px;margin-top:4px;font-size:12px;'
        f'line-height:18px;font-weight:600;white-space:nowrap;">{_e(word)}</span>'
    )


def _cell(value: str, sub: str, p: Palette, *, align: str = "right", hide_narrow: bool = False) -> str:
    """A figure over its label; the figure keeps its own no-break spaces, a short label ('by Dec 2027') stays on one
    line, a longer one ('breached at € -900.000') may wrap so the table fits a phone."""
    hide = _HIDE_NARROW if hide_narrow else ""
    label = _e(sub).replace(" ", "&nbsp;") if len(sub) <= 12 else _e(sub)
    return (
        f'<td align="{align}" valign="top"{hide} style="padding:8px 4px;border-top:1px solid {p.rule};'
        f'font-size:14px;line-height:19px;color:{p.ink};">{_e(value)}'
        f'<br><span style="font-size:11px;line-height:15px;color:{p.muted};">{label}</span></td>'
    )


def _judged_against(bank: BankProfile, kr: Result) -> tuple[str, str]:
    """The figure the status is judged against now, as the page's third tile shows it, and what it is."""

    def v(x: float | None) -> str:
        return format_unit(bank, str(kr["unit"]), x, kr.get("digits"))

    rule = kr["status_rule"]
    if rule["kind"] == "glide":
        judged = kr.get("judged") or []
        return v(judged[-1].get("expected") if judged else None), "the line now"
    return v(rule.get("on_track_at")), f"breached at {v(rule.get('breached_at'))}"


def _kr_table(bank: BankProfile, result: Result, p: Palette, *, full: bool) -> str:
    """Per key result: the status (and a frozen-inputs flag), now, the figure that decides the status, the next
    target; the attachment adds the baseline. Every figure as the OKR page writes it."""
    columns = [("Now", False), ("On track at", False), ("Next target", False)]
    if full:
        columns.append(("Baseline", True))
    head = (
        f'<tr><th align="left" style="padding:6px 6px 6px 0;font-size:11px;line-height:15px;color:{p.muted};'
        f'font-weight:600;text-transform:uppercase;letter-spacing:0.04em;">Key result</th>'
        + "".join(
            f'<th align="right"{_HIDE_NARROW if narrow else ""} style="padding:6px 4px;font-size:11px;line-height:15px;color:{p.muted};font-weight:600;'
            f'text-transform:uppercase;letter-spacing:0.04em;">{h}</th>'
            for h, narrow in columns
        )
        + "</tr>"
    )
    rows = []
    for kr in result["key_results"]:

        def v(x: float | None, kr: Result = kr) -> str:
            return format_unit(bank, str(kr["unit"]), x, kr.get("digits"))

        target = next_target(kr)
        line, line_sub = _judged_against(bank, kr)
        frozen = (
            '<br><span style="font-size:11px;line-height:15px;color:#8a5600;">judged on frozen inputs</span>'
            if kr.get("stale_inputs")
            else ""
        )
        cells = [
            _cell(v(kr.get("value")), month_label(kr["as_of"]), p),
            _cell(line, line_sub, p),
            _cell(v(target["value"]), f"by {month_label(target['horizon'])}", p),
        ]
        if full:
            cells.append(_cell(v(kr["baseline"]["value"]), month_label(kr["baseline"]["as_of"]), p, hide_narrow=True))
        rows.append(
            "<tr>"
            f'<td valign="top" style="padding:8px 6px 8px 0;border-top:1px solid {p.rule};font-size:14px;'
            f'line-height:19px;color:{p.ink};"><span style="color:{p.muted};font-size:12px;">'
            f"{_e(str(kr['key']).upper())}</span> {_e(kr['title'])}<br>{status_pill(str(kr['status']), p)}{frozen}</td>"
            + "".join(cells)
            + "</tr>"
        )
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="border-collapse:collapse;font-family:{p.body_font};">{head}{"".join(rows)}</table>'
    )


def _details(bank: BankProfile, result: Result, p: Palette) -> str:
    """The attachment's fold-out, open: per key result the rule, how it is measured and read, the caveats."""
    blocks = []
    for kr in result["key_results"]:
        items = [
            f'<p style="margin:0 0 6px 0;font-size:14px;line-height:20px;font-weight:600;color:{p.ink};">'
            f"{_e(str(kr['key']).upper())} {_e(kr['title'])}</p>",
            f'<p style="margin:0 0 6px 0;font-size:13px;line-height:19px;color:{p.ink};">{_e(rule_sentence(bank, kr))}</p>',
        ]
        if judged_line(bank, kr):
            items.append(
                f'<p style="margin:0 0 6px 0;font-size:13px;line-height:19px;color:{p.ink};">'
                f"The months judged: {_e(judged_line(bank, kr))}.</p>"
            )
        if kr.get("stale_inputs"):
            items.append(
                f'<p style="margin:0 0 6px 0;font-size:13px;line-height:19px;color:#8a5600;">'
                f"Judged on frozen inputs: {_e(kr['stale_inputs'])}</p>"
            )
        items.append(
            f'<p style="margin:0 0 6px 0;font-size:13px;line-height:19px;color:{p.ink};">{_e(kr["how_to_read"])}</p>'
        )
        items.append(
            f'<p style="margin:0 0 6px 0;font-size:12px;line-height:17px;color:{p.muted};">'
            f"How it is measured: {_e(kr['how_measured'])}</p>"
        )
        for c in kr.get("caveats", []):
            items.append(
                f'<p style="margin:0 0 4px 0;font-size:12px;line-height:17px;color:{p.muted};">Caveat: {_e(c)}</p>'
            )
        if kr.get("error"):
            items.append(
                f'<p style="margin:0 0 4px 0;font-size:12px;line-height:17px;color:{p.muted};">'
                f"The query did not answer: {_e(kr['error'])}</p>"
            )
        blocks.append(f'<tr><td style="padding:10px 0;border-top:1px solid {p.rule};">{"".join(items)}</td></tr>')
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="border-collapse:collapse;font-family:{p.body_font};margin-top:8px;">{"".join(blocks)}</table>'
    )


def _section(bank: BankProfile, s: DomainSection, p: Palette, *, full: bool) -> str:
    r = s.result
    by = "the model" if s.authored_by != "rules" else f"the rules ({s.rules_reason})"
    parts = [
        f'<h2 style="margin:0 0 4px 0;font-family:{p.heading_font};font-size:20px;line-height:26px;'
        f'font-weight:700;color:{p.ink};">{_e(r["title"])}</h2>',
        f'<p style="margin:0 0 12px 0;font-size:13px;line-height:18px;color:{p.muted};">'
        f"{_e(counts_sentence(bank, r['key_results']))}</p>",
    ]
    parts.append(
        f'<p style="margin:0 0 12px 0;font-size:14px;line-height:20px;color:{p.ink};">'
        f"<strong>Objective.</strong> {_e(r['objective'])}</p>"
    )
    parts.append(
        f'<p style="margin:0 0 4px 0;font-size:15px;line-height:22px;color:{p.ink};">{_e(s.narrative)}</p>'
        f'<p style="margin:0 0 14px 0;font-size:11px;line-height:15px;color:{p.muted};">Written by {_e(by)}'
        f"{'' if s.authored_by == 'rules' else ' (' + _e(s.authored_by) + ')'} from the figures below.</p>"
    )
    parts.append(_kr_table(bank, r, p, full=full))
    if full:
        parts.append(_details(bank, r, p))
    if r["impediments"]:
        items = "".join(
            f'<li style="margin:0 0 6px 0;font-size:13px;line-height:19px;color:{p.ink};">{_e(i)}</li>'
            for i in r["impediments"]
        )
        parts.append(
            f'<p style="margin:16px 0 6px 0;font-size:13px;line-height:18px;font-weight:600;color:{p.ink};">'
            f'What stands in the way</p><ul style="margin:0;padding:0 0 0 18px;">{items}</ul>'
        )
    if s.link:
        parts.append(
            f'<p style="margin:12px 0 0 0;font-size:14px;line-height:20px;">'
            f'<a href="{_e(s.link)}" style="color:{p.ink};font-weight:600;text-decoration:underline;">'
            f"Open {_e(r['title'])} on the desk</a></p>"
        )
    return (
        f'<tr><td class="bd-pad" style="padding:24px 20px;border-top:1px solid {p.rule};font-family:{p.body_font};">'
        f"{''.join(parts)}</td></tr>"
    )


def _summary_rows(bank: BankProfile, result: Result, p: Palette) -> str:
    """Under a domain's counts in the summary, every key result worst first: its status on a pill (the word, never
    the colour alone), its title, and the figure that decided the status as the OKR page's heading writes it
    (CAU-2214); 'n/a' when it is not measured."""
    rows = []
    for kr in sorted(result["key_results"], key=lambda k: SUMMARY_ORDER.index(str(k["status"]))):
        measured = not kr.get("error") and kr.get("value") is not None
        line = headline_text(bank, kr) if measured else f"n/a at {month_label(str(kr['as_of']))}"
        rows.append(
            '<tr><td width="112" valign="top" style="width:112px;padding:2px 8px 5px 0;">'
            f"{status_pill(str(kr['status']), p)}</td>"
            f'<td valign="top" style="padding:7px 0 5px 0;font-size:14px;line-height:19px;color:{p.ink};">'
            f"{_e(kr['title'])}"
            f'<br><span style="font-size:13px;line-height:18px;color:{p.muted};">{_e(line)}</span></td></tr>'
        )
    return (
        '<tr><td colspan="2" style="padding:0 0 6px 0;"><table role="presentation" width="100%" cellpadding="0" '
        f'cellspacing="0" border="0" style="border-collapse:collapse;">{"".join(rows)}</table></td></tr>'
    )


def render_html(
    profile: ProfileKey,
    p: Palette,
    subject: str,
    day: str,
    as_of: str,
    sections: Sequence[DomainSection],
    *,
    full: bool,
) -> str:
    bank = PROFILES[profile]
    every = [kr for s in sections for kr in s.result["key_results"]]
    overview = "".join(
        f'<tr><td style="padding:8px 0 4px 0;border-top:1px solid {p.rule};font-size:14px;line-height:19px;'
        f'font-weight:700;color:{p.ink};">{_e(s.result["title"])}</td>'
        f'<td align="right" valign="top" style="padding:8px 0 4px 12px;border-top:1px solid {p.rule};font-size:13px;'
        f'line-height:19px;color:{p.muted};">{_e(counts_sentence(bank, s.result["key_results"]).split(": ", 1)[-1])}</td></tr>'
        + _summary_rows(bank, s.result, p)
        for s in sections
    )
    kind = "full report" if full else "summary"
    preheader = f"{counts_sentence(bank, every)}; judged as of {month_label(as_of)}."
    attached = "" if full else " The full report, with how every key result is measured and its caveats, is attached."
    intro = (
        f'<p style="margin:0 0 16px 0;font-size:14px;line-height:20px;color:{p.ink};">Every domain\'s key results '
        f"judged as of {_e(month_label(as_of))} by the rule written in the OKR configuration, the same figures the "
        f"desk's OKR pages show.{_e(attached)}</p>\n"
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="border-collapse:collapse;margin:0 0 8px 0;">{overview}</table>'
    )
    footer = (
        f"Synthetic data, generated for the demo; no client data. Each figure is the formula in "
        f"src/apps/{_e(profile)}/okr.yaml applied to the saved queries; each paragraph may use only those figures, "
        f"which a number guard checks before it is sent. Sent {_e(day)} by the Book Desk from {_e(SENDER)}."
    )
    return mail_document(
        p,
        title=subject,
        eyebrow=f"{_e(bank.bank_name)} Book Desk &middot; OKR {kind}",
        preheader=preheader,
        intro_html=intro,
        sections_html="".join(_section(bank, s, p, full=full) for s in sections),
        footer_html=footer,
    )


def mail_document(
    p: Palette, *, title: str, eyebrow: str, preheader: str, intro_html: str, sections_html: str, footer_html: str
) -> str:
    """The frame of every Book Desk mail, the OKR mail's and the dashboard mail's (CAU-2164): a 640-pixel column
    under the bank's accent with the eyebrow, the title and the intro, the sections as table rows, the footer band.
    `eyebrow` and the `*_html` arguments are HTML the caller escaped; `title` and `preheader` are text."""
    return f"""<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>{_e(title)}</title>
<style>
@media only screen and (max-width: 480px) {{ .bd-hide {{ display: none !important; }} .bd-pad {{ padding-left: 16px !important; padding-right: 16px !important; }} }}
</style>
<!--[if mso]><noscript><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml></noscript><![endif]-->
</head>
<body style="margin:0;padding:0;background:{p.paper};">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;">{_e(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{p.paper};">
<tr><td align="center" style="padding:24px 8px;">
<table role="presentation" width="640" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:640px;background:#ffffff;border-top:4px solid {p.accent};">
<tr><td class="bd-pad" style="padding:24px 20px 8px 20px;font-family:{p.body_font};">
<p style="margin:0 0 4px 0;font-size:12px;line-height:16px;letter-spacing:0.06em;text-transform:uppercase;color:{p.muted};">{eyebrow}</p>
<h1 style="margin:0 0 8px 0;font-family:{p.heading_font};font-size:24px;line-height:30px;font-weight:700;color:{p.ink};">{_e(title)}</h1>
{intro_html}
</td></tr>
{sections_html}
<tr><td style="padding:18px 20px 24px 20px;border-top:1px solid {p.rule};background:{p.band};font-family:{p.body_font};font-size:12px;line-height:17px;color:{p.muted};">
{footer_html}
</td></tr>
</table>
</td></tr>
</table>
</body>
</html>
"""
