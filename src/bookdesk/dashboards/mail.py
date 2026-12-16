"""
The mail of one scheduled dashboard run (CAU-2164), in the OKR mail's frame (`bookdesk.okr.report.mail_document`,
its palette and its status badge): what to look at first, then per tile its title, its status where a rule
gives one, its figures and the interpretation's sentences, a tile that failed named with its error class,
and the deep link to the dashboard page of the bank's app. HTML for mail clients, as the OKR mail: tables,
inline styles, no image, no script, no external resource.
"""

from __future__ import annotations

import html
from collections.abc import Sequence
from dataclasses import dataclass

from bookdesk.adapters.graph_mail import SENDER
from bookdesk.dashboards.interpret import Interpretation, TileFigures
from bookdesk.dashboards.spec import DashboardSpec
from bookdesk.okr.present import month_label
from bookdesk.okr.report import SYSTEM_FONTS, Palette, mail_document, palette_of, status_pill
from bookdesk.okr.schema import OkrConfig
from bookdesk.profiles import PROFILES, ProfileKey

FAILED_INK = "#af2b25"  # the destructive colour of the status badges


@dataclass(frozen=True)
class DashboardMail:
    subject: str
    html: str
    link: str


def _e(text: object) -> str:
    return html.escape(str(text), quote=True)


def palette_for(profile: ProfileKey, okr: OkrConfig | None) -> Palette:
    """The bank's mail look from its OKR configuration; plain ink on white under its brand colour without one."""
    if okr is not None:
        return palette_of(okr)
    accent = PROFILES[profile].brand.primary
    return Palette("#ffffff", "#1a1a1a", "#6d6d6d", "#e5e5e5", "#f5f5f5", accent, SYSTEM_FONTS, SYSTEM_FONTS)


def dashboard_link(app_url: str, dashboard_id: str) -> str:
    """The dashboard page of the bank's app, whose header shows the last run's month."""
    return f"{app_url.rstrip('/')}/dashboards/{dashboard_id}" if app_url else ""


def _tile_row(t: TileFigures, reading: str, p: Palette) -> str:
    head = (
        f'<p style="margin:0 0 4px 0;font-size:15px;line-height:21px;font-weight:600;color:{p.ink};">{_e(t.title)}</p>'
    )
    if not t.ok:
        body = (
            f'<p style="margin:0;font-size:14px;line-height:20px;color:{FAILED_INK};">'
            f"Not refreshed: the tile's query failed with {_e(t.error_class)}. The other tiles ran.</p>"
        )
        return f'<tr><td style="padding:12px 0;border-top:1px solid {p.rule};">{head}{body}</td></tr>'
    parts = [head]
    if t.status:
        parts.append(
            f"{status_pill(t.status, p)}"
            f'<p style="margin:4px 0 6px 0;font-size:12px;line-height:17px;color:{p.muted};">By {_e(t.status_basis)}.</p>'
        )
    parts.append(f'<p style="margin:0 0 6px 0;font-size:14px;line-height:20px;color:{p.ink};">{_e(t.figures)}</p>')
    if reading:
        parts.append(f'<p style="margin:0;font-size:14px;line-height:20px;color:{p.ink};">{_e(reading)}</p>')
    return f'<tr><td style="padding:12px 0;border-top:1px solid {p.rule};">{"".join(parts)}</td></tr>'


def render_dashboard_mail(
    profile: ProfileKey,
    okr: OkrConfig | None,
    spec: DashboardSpec,
    as_of: str,
    day: str,
    tiles: Sequence[TileFigures],
    reading: Interpretation,
    link: str,
) -> DashboardMail:
    """The subject and the body of one run's mail."""
    bank = PROFILES[profile]
    p = palette_for(profile, okr)
    month = month_label(as_of)
    subject = f"{spec.title}: {bank.bank_name} dashboard, data as of {month}"
    failed = [t for t in tiles if not t.ok]
    partial = (
        f" {len(failed)} of {len(tiles)} tiles could not be refreshed; each is named below with its error."
        if failed
        else ""
    )
    intro = (
        f'<p style="margin:0 0 16px 0;font-size:14px;line-height:20px;color:{p.ink};">Your scheduled dashboard, '
        f"refreshed {_e(day)} with data as of {_e(month)}. Its question: “{_e(spec.question)}”{_e(partial)}</p>"
    )
    by = (
        f"Written by the rules ({_e(reading.rejection)}): the figures below are the run's own."
        if reading.authored_by == "rules"
        else f"Written by the model ({_e(reading.authored_by)}) from the figures below, which a number guard checked."
    )
    first = (
        f'<tr><td class="bd-pad" style="padding:20px 20px 8px 20px;border-top:1px solid {p.rule};'
        f'font-family:{p.body_font};"><h2 style="margin:0 0 6px 0;font-family:{p.heading_font};font-size:18px;'
        f'line-height:24px;font-weight:700;color:{p.ink};">What to look at first</h2>'
        f'<p style="margin:0 0 4px 0;font-size:15px;line-height:22px;color:{p.ink};">{_e(reading.first)}</p>'
        f'<p style="margin:0;font-size:11px;line-height:15px;color:{p.muted};">{by}</p></td></tr>'
    )
    rows = "".join(_tile_row(t, reading.readings.get(t.tile_id, ""), p) for t in tiles)
    tiles_html = (
        f'<tr><td class="bd-pad" style="padding:8px 20px 20px 20px;font-family:{p.body_font};">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="border-collapse:collapse;">{rows}</table>'
    )
    if link:
        tiles_html += (
            f'<p style="margin:16px 0 0 0;font-size:14px;line-height:20px;"><a href="{_e(link)}" '
            f'style="color:{p.ink};font-weight:600;text-decoration:underline;">Open the dashboard on the desk</a></p>'
        )
    tiles_html += "</td></tr>"
    footer = (
        f"Synthetic data, generated for the demo; no client data. Each figure is the tile's saved query or checked SQL "
        f"run as of {_e(month)}; the words may use only those figures, which a number guard checks before the mail is "
        f"sent. A status comes from thresholds you set or from the bank's OKR configuration, never from the model. "
        f"Sent {_e(day)} by the Book Desk from {_e(SENDER)}."
    )
    body = mail_document(
        p,
        title=subject,
        eyebrow=f"{_e(bank.bank_name)} Book Desk &middot; Scheduled dashboard",
        preheader=f"{reading.first}"[:180],
        intro_html=intro,
        sections_html=first + tiles_html,
        footer_html=footer,
    )
    return DashboardMail(subject=subject, html=body, link=link)
