"""
CAU-2155: the daily OKR mail of a bank. Rendered from the evaluated domains of `okr-2026-09.json`
(what the OKR pages received), every key result's row carries the page's strings
(`page-figures-2026-09.json`); the HTML is mail-safe; `build_report` evaluates every domain through
`evaluate_domain`, narrates each through the shared narrator and falls back to the rules text.
CAU-2214: the summary at the top names every key result, worst first, with its status and figures.
"""

from __future__ import annotations

import copy
import html as htmllib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from bookdesk.agents.narrator import Narrator
from bookdesk.banks import okr_configs, query_catalog
from bookdesk.config import DATA_OUT_DIR
from bookdesk.data import DuckDbQueryService, default_duckdb_paths
from bookdesk.model import NoModel
from bookdesk.okr import OkrConfig
from bookdesk.okr.present import STATUS_TEXT, counts_sentence
from bookdesk.okr.report import (
    STATUS_COLOURS,
    DomainSection,
    build_report,
    context_block,
    figures_block,
    palette_of,
    render_html,
    rules_narrative,
)
from bookdesk.profiles import PROFILES, ProfileKey

from .okr_builders import FLOWS, HAVE_DATA, kr_dict

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures"
RESULTS: dict[str, Any] = json.loads((FIXTURES / "okr-2026-09.json").read_text("utf-8"))
PAGE: dict[str, Any] = json.loads((FIXTURES / "page-figures-2026-09.json").read_text("utf-8"))
BANKS: list[ProfileKey] = ["cauchy"]
CONFIGS = okr_configs()
APPS = Path(__file__).resolve().parents[3] / "src" / "apps"
# each bank's tokens sit in its own skin (src/apps/<bank>/ui/skin.css)
CSS = "\n".join((APPS / bank / "ui" / "skin.css").read_text("utf-8") for bank in ("cauchy",))


@pytest.mark.parametrize("bank", BANKS)
def test_the_mail_wears_the_banks_tokens_from_its_configuration_and_profile(bank: ProfileKey) -> None:
    block = CSS.split(f'html[data-bank="{bank}"] {{', 1)[1].split("}", 1)[0]
    tokens = dict(re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", block))
    p = palette_of(CONFIGS[bank])
    css = {
        "paper": "--background",
        "ink": "--foreground",
        "muted": "--muted-foreground",
        "rule": "--border",
        "band": "--bank-band",
    }
    assert {k: getattr(p, k) for k in css} == {k: tokens[v] for k, v in css.items()}
    assert p.accent.lower() == tokens["--bank-accent"] == PROFILES[bank].brand.primary.lower()
    assert "var(" not in p.heading_font + p.body_font and "sans-serif" in p.body_font


def sections(bank: ProfileKey) -> list[DomainSection]:
    out = []
    for domain, result in RESULTS["banks"][bank]["domains"].items():
        out.append(
            DomainSection(
                result=result,
                link=f"https://app.example/okr/{domain}",
                figures=figures_block(PROFILES[bank], result),
                context=context_block(result),
                narrative=rules_narrative(PROFILES[bank], result),
                authored_by="rules",
                rules_reason="no model configured",
            )
        )
    return out


def render(bank: ProfileKey, *, full: bool = False) -> str:
    return render_html(
        bank,
        palette_of(CONFIGS[bank]),
        f"{PROFILES[bank].bank_name} OKR summary, 19 Oct 2026",
        "19 Oct 2026",
        "2026-09",
        sections(bank),
        full=full,
    )


def row_of(html: str, title: str) -> str:
    """The table row whose first cell holds this key result's title."""
    rows = [r for r in html.split("<tr>") if f"</span> {title}<br>" in r.replace("&#x27;", "'")]
    assert len(rows) == 1, title
    return rows[0]


@pytest.mark.parametrize("bank", BANKS)
def test_every_domain_is_a_section_and_every_row_carries_the_pages_figures(bank: ProfileKey) -> None:
    body, full = render(bank), render(bank, full=True)
    for domain, result in RESULTS["banks"][bank]["domains"].items():
        assert f">{result['title']}</h2>" in body
        assert f'href="https://app.example/okr/{domain}"' in body
        for kr, page in zip(result["key_results"], PAGE["banks"][bank][domain], strict=True):
            # the next target: the first at or after the as-of month, as the status heads for it now
            horizons = sorted(t["horizon"] for t in kr["targets"])
            index = next((i for i, h in enumerate(horizons) if h >= kr["as_of"]), len(horizons) - 1)
            target = page["targets"][index]
            shown = (page["value"], page["as_of"], page["on_track_at"], target["value"], page["status"])
            for html, texts in ((body, shown), (full, (*shown, page["baseline"], page["baseline_as_of"]))):
                row = row_of(html, kr["title"]).replace("&nbsp;", " ")  # month labels are kept on one line
                for text in texts:
                    assert f">{text}<" in row, (kr["key"], text)
                assert f"by {target['horizon']}<" in row
                assert ("judged on frozen inputs" in row) == bool(kr.get("stale_inputs"))
            assert f">{page['baseline']}<" not in row_of(body, kr["title"]) or page["baseline"] in shown


# --------------------------------------------------------------------------------------------
# the summary (CAU-2214)

WORST_FIRST = ["breached", "behind", "unknown", "at_baseline", "on_track"]
KR_ROW = re.compile(
    r"background:(#[0-9a-f]{6});[^>]*>([^<]+)</span></td><td[^>]*>([^<]+)<br><span[^>]*>([^<]+)</span></td></tr>"
)


def summary_of(html: str) -> dict[str, tuple[str, list[dict[str, str]]]]:
    """Per domain title in the summary (between the heading and the first section): its counts cell and its key
    results in the order shown, each with the pill's colour and word, the title and the line under it."""
    block = html.split("</h1>", 1)[1].split("<h2", 1)[0]
    domains = re.split(r'<tr><td style="padding:8px 0 4px 0;[^"]*">', block)[1:]
    out = {}
    for part in domains:
        title, rest = part.split("</td>", 1)
        counts = re.search(r'<td align="right"[^>]*>([^<]*)</td>', rest)
        assert counts, title
        rows = [
            dict(zip(("colour", "word", "title", "line"), map(htmllib.unescape, m), strict=True))
            for m in KR_ROW.findall(rest)
        ]
        assert len(rows) == rest.count('<td width="112"'), title
        out[htmllib.unescape(title)] = (htmllib.unescape(counts.group(1)), rows)
    return out


@pytest.mark.parametrize("bank", BANKS)
def test_the_summary_names_every_key_result_with_its_status_and_the_pages_heading(bank: ProfileKey) -> None:
    body = render(bank)
    summary = summary_of(body)
    assert summary == summary_of(render(bank, full=True))  # the attachment opens on the same summary
    domains = RESULTS["banks"][bank]["domains"]
    assert list(summary) == [r["title"] for r in domains.values()]
    for domain, result in domains.items():
        rows = {row["title"]: row for row in summary[result["title"]][1]}
        assert len(rows) == len(result["key_results"])
        for kr, page in zip(result["key_results"], PAGE["banks"][bank][domain], strict=True):
            row = rows[kr["title"]]
            assert row["word"] == STATUS_TEXT[kr["status"]] == page["status"]
            assert row["colour"] == STATUS_COLOURS[kr["status"]][0]
            # the figure that decided the status, as the OKR page's heading writes it after the title
            assert f"{kr['title']}: {row['line']}" == page["headline"]


# the rows that read against their pill while they showed Now against the next target (CAU-2214 review round 1)
DECIDED = [
    ("cauchy", "fraud", "kr1", "behind in Aug 2026 at 3,25 per 1.000 against the 2 per 1.000 on-track level"),
]


@pytest.mark.parametrize(("bank", "domain", "key", "text"), DECIDED)
def test_a_summary_row_leads_with_what_decided_its_status(bank: ProfileKey, domain: str, key: str, text: str) -> None:
    result = RESULTS["banks"][bank]["domains"][domain]
    kr = next(k for k in result["key_results"] if k["key"] == key)
    row = next(r for r in summary_of(render(bank))[result["title"]][1] if r["title"] == kr["title"])
    assert row["line"].startswith(text) and row["word"] == STATUS_TEXT[kr["status"]]
    assert "next target" not in row["line"]


@pytest.mark.parametrize("bank", BANKS)
def test_the_summary_orders_each_domain_worst_first_and_keeps_its_counts(bank: ProfileKey) -> None:
    summary = summary_of(render(bank))
    for result in RESULTS["banks"][bank]["domains"].values():
        counts, rows = summary[result["title"]]
        assert counts == counts_sentence(PROFILES[bank], result["key_results"]).split(": ", 1)[1]
        expected = sorted(result["key_results"], key=lambda kr: WORST_FIRST.index(kr["status"]))
        assert [r["title"] for r in rows] == [kr["title"] for kr in expected]
    # the fixtures hold every status but "not measured", which the next test plants
    seen = {kr["status"] for r in RESULTS["banks"][bank]["domains"].values() for kr in r["key_results"]}
    assert seen >= {"breached", "behind", "on_track"}


def test_a_key_result_not_measured_reads_not_measured_with_n_a() -> None:
    result = copy.deepcopy(RESULTS["banks"]["cauchy"]["domains"]["primary-bank"])
    planted = result["key_results"][4]  # at the baseline in the fixture
    planted.update(value=None, series=[], judged=[], status="unknown", progress=None, error="no such column")
    s = DomainSection(result=result, link="", figures="", context="", narrative="n", authored_by="rules")
    html = render_html("cauchy", palette_of(CONFIGS["cauchy"]), "S", "19 Oct 2026", "2026-09", [s], full=False)
    counts, rows = summary_of(html)[result["title"]]
    assert "1 not measured" in counts
    assert [r["word"] for r in rows] == ["Breached", "Breached", "Behind", "Not measured", "At baseline"]
    row = rows[3]
    assert (row["title"], row["colour"], row["line"]) == (
        planted["title"],
        STATUS_COLOURS["unknown"][0],
        "n/a at Sep 2026",
    )
    assert rows[4]["colour"] == STATUS_COLOURS["at_baseline"][0]
    assert len({bg for bg, _ in STATUS_COLOURS.values()}) == len(STATUS_TEXT)  # one colour per status


@pytest.mark.parametrize("bank", BANKS)
def test_the_body_is_mail_safe_and_under_gmails_clip(bank: ProfileKey) -> None:
    html = render(bank)
    assert len(html.encode("utf-8")) < 100_000
    lowered = html.lower()
    for banned in (
        "<img",
        "<script",
        "<link",
        "url(",
        "display:flex",
        "display:grid",
        "@import",
        "var(--",
        "<div class",
    ):
        assert banned not in lowered, banned
    assert re.findall(r'(?:src|href)="(https?://[^"]+)"', html) == [
        f"https://app.example/okr/{d}" for d in RESULTS["banks"][bank]["domains"]
    ]
    styles = re.findall(r"<style>(.*?)</style>", html, flags=re.S)
    assert len(styles) == 1 and len(styles[0]) < 1000 and html.index("<style>") < html.index("<body")
    assert '<html lang="en"' in html and 'role="presentation"' in html and "max-width:640px" in html


@pytest.mark.parametrize("bank", BANKS)
def test_the_attachment_adds_the_objective_rule_measurement_and_caveats(bank: ProfileKey) -> None:
    body, full = render(bank), render(bank, full=True)
    kr = next(iter(RESULTS["banks"][bank]["domains"].values()))["key_results"][0]
    for text in ("How it is measured:", "Caveat:", "Judged ", "The months judged:"):
        assert text in full and text not in body
    assert "Objective." in body and "Objective." in full
    assert "is attached" in body and "is attached" not in full
    assert kr["how_to_read"].split(";")[0][:30] in full.replace("&#x27;", "'")


def test_text_is_escaped() -> None:
    result = {**RESULTS["banks"]["cauchy"]["domains"]["fraud"], "title": "Fraud <script>"}
    s = DomainSection(result=result, link="", figures="", context="", narrative="a < b & c", authored_by="m")
    html = render_html("cauchy", palette_of(CONFIGS["cauchy"]), "S", "19 Oct 2026", "2026-09", [s], full=False)
    assert "Fraud &lt;script&gt;" in html and "a &lt; b &amp; c" in html and "<script>" not in html


def test_the_rules_paragraph_names_what_needs_a_look_without_a_new_number() -> None:
    result = RESULTS["banks"]["cauchy"]["domains"]["fraud"]
    text = rules_narrative(PROFILES["cauchy"], result)
    # the Cauchy fraud domain at Sep 2026 over the data observed at the window end (CAU-2180)
    assert (
        text.startswith("5 key results: 1 on track, 1 behind, 3 breached.")
        and "Breached: " in text
        and "Behind: " in text
    )


# --------------------------------------------------------------------------------------------
# build_report


def config(**report: Any) -> OkrConfig:
    krs = [kr_dict(), kr_dict(key="kr2", title="Second"), kr_dict(key="kr3", title="Third")]
    body: dict[str, Any] = {
        "bank": "cauchy",
        "written": "2026-10-19",
        "domains": [
            {
                "domain": "deposits",
                "title": "Deposits and margin",
                "page": "/deposits",
                "objective": "Keep the savings.",
                "impediments": ["The ECB moved."],
                "key_results": krs,
            }
        ],
    }
    if report:
        body["report"] = report
    return OkrConfig.model_validate(body)


STYLE = {"paper": "#ffffff", "ink": "#000000", "muted": "#666666", "rule": "#dddddd", "band": "#eeeeee"}
REPORT = {
    "recipients": ["a@cauchy.io"],
    "app_url": "https://app.example/",
    "timezone": "Europe/Amsterdam",
    "style": {**STYLE, "heading_font": "Georgia, serif", "body_font": "Arial, sans-serif"},
}


class FakeModel:
    provider = "anthropic"
    model = "fake-model"

    def __init__(self, narrative: str) -> None:
        self.narrative = narrative

    def complete_json(self, req: Any, schema: Any) -> Any:
        from bookdesk.model import StructuredResponse

        return StructuredResponse(
            value=schema.model_validate({"narrative": self.narrative}), input_tokens=1, output_tokens=1
        )


def test_build_report_evaluates_narrates_and_addresses_the_mail() -> None:
    lines: list[str] = []
    mail = build_report(
        config(**REPORT),
        lambda key, parameters: FLOWS,
        Narrator(FakeModel("Savings still leave at € -668.390 a month.")),  # type: ignore[arg-type]
        today=date(2026, 10, 19),
        progress=lines.append,
    )
    assert (
        mail.subject == "Cauchy Bank OKR summary, 19 Oct 2026"
        and mail.recipients == ["a@cauchy.io"]
        and mail.as_of == "2026-09"
    )
    assert [s.result["domain"] for s in mail.sections] == ["deposits"]
    section = mail.sections[0]
    assert section.narrative == "Savings still leave at € -668.390 a month." and section.authored_by == "fake-model"
    assert section.link == "https://app.example/okr/deposits"
    assert [kr["status"] for kr in section.result["key_results"]] == ["behind"] * 3
    assert mail.attachment[0] == "cauchy-okr-summary-2026-10-19.html" and b"How it is measured" in mail.attachment[1]
    assert (mail.model, mail.calls) == ("fake-model", 1)
    assert lines == ["deposits: kr1 behind, kr2 behind, kr3 behind; narrative by fake-model"]


def test_an_invented_figure_sends_the_rules_paragraph_and_says_why() -> None:
    mail = build_report(
        config(**REPORT),
        lambda key, parameters: FLOWS,
        Narrator(FakeModel("Savings leave at € 9.999.999 a month.")),  # type: ignore[arg-type]
        today=date(2026, 10, 19),
    )
    section = mail.sections[0]
    assert section.authored_by == "rules" and section.narrative.startswith("3 key results: 3 behind.")
    assert section.rules_reason == "the model's paragraph used a number not in the figures"
    assert "the rules (the model&#x27;s paragraph used a number not in the figures)" in mail.html


class FailingModel(FakeModel):
    def complete_json(self, req: Any, schema: Any) -> Any:
        from bookdesk.model import ModelError

        raise ModelError("The model returned no structured reply (stop reason max_tokens)")


def test_a_failed_call_and_an_unreadable_key_are_named_as_such() -> None:
    run = lambda key, parameters: FLOWS  # noqa: E731
    failed = build_report(config(**REPORT), run, Narrator(FailingModel("")), today=date(2026, 10, 19))  # type: ignore[arg-type]
    assert failed.sections[0].rules_reason == "the model call failed"
    assert "the rules (the model call failed)" in failed.html
    off = build_report(
        config(**REPORT), run, Narrator(NoModel(), "the model key could not be read"), today=date(2026, 10, 19)
    )
    assert "the rules (the model key could not be read)" in off.html


def test_to_overrides_the_configured_recipients_and_none_at_all_is_an_error() -> None:
    run = lambda key, parameters: FLOWS  # noqa: E731
    mail = build_report(
        config(**REPORT), run, Narrator(NoModel()), today=date(2026, 10, 19), recipients=["b@cauchy.io", " "]
    )
    assert mail.recipients == ["b@cauchy.io"] and "no model configured" in mail.html
    with pytest.raises(ValueError, match="No recipients"):
        build_report(config(), run, Narrator(NoModel()), today=date(2026, 10, 19))


@pytest.mark.skipif(not HAVE_DATA, reason="needs data/out/<bank>.duckdb")
@pytest.mark.parametrize("bank", BANKS)
def test_both_banks_over_duckdb_carry_every_configured_domain_with_the_pages_statuses(bank: ProfileKey) -> None:
    queries = query_catalog()
    cfg = okr_configs(queries)[bank]
    service = DuckDbQueryService(default_duckdb_paths(DATA_OUT_DIR), queries)
    try:
        mail = build_report(
            cfg,
            lambda key, parameters: service.run_query(bank, key, parameters),
            Narrator(NoModel()),
            today=date(2026, 10, 19),
        )
    finally:
        service.close()
    assert [s.result["domain"] for s in mail.sections] == [d.domain for d in cfg.domains]
    assert mail.recipients == cfg.report.recipients if cfg.report else False
    for s in mail.sections:
        expected = RESULTS["banks"][bank]["domains"][s.result["domain"]]["key_results"]
        assert [kr["status"] for kr in s.result["key_results"]] == [kr["status"] for kr in expected]
        assert f"{cfg.report.app_url}/okr/{s.result['domain']}" == s.link if cfg.report else False
