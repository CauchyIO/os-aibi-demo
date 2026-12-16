"""
CAU-2155 AC1: the mail writes every key-result figure as the OKR page writes it. The fixture
`page-figures-2026-09.json` is the client's own `formatUnit` and status badge (`src/ui/pages/okr.tsx`,
written by `fixtures/capture_page_figures.mjs`) applied to the 29 evaluated key results of
`okr-2026-09.json` and to probe values in every unit for the bank.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bookdesk.okr.present import (
    STATUS_TEXT,
    counts_sentence,
    date_label,
    format_unit,
    headline,
    month_label,
    rule_sentence,
)
from bookdesk.profiles import PROFILES

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures"
PAGE: dict[str, Any] = json.loads((FIXTURES / "page-figures-2026-09.json").read_text("utf-8"))
RESULTS: dict[str, Any] = json.loads((FIXTURES / "okr-2026-09.json").read_text("utf-8"))


def pairs() -> list[tuple[str, str, dict[str, Any], dict[str, Any]]]:
    out = []
    for bank, b in RESULTS["banks"].items():
        for domain, d in b["domains"].items():
            out += [
                (bank, domain, kr, page) for kr, page in zip(d["key_results"], PAGE["banks"][bank][domain], strict=True)
            ]
    return out


def test_the_fixture_covers_every_key_result_of_the_bank() -> None:
    assert len(pairs()) == 29


@pytest.mark.parametrize(("bank", "domain", "kr", "page"), pairs(), ids=lambda x: x if isinstance(x, str) else "")
def test_every_figure_equals_the_pages(bank: str, domain: str, kr: dict[str, Any], page: dict[str, Any]) -> None:
    profile = PROFILES[bank]

    def f(value: float | None) -> str:
        return format_unit(profile, kr["unit"], value, kr.get("digits"))

    rule = kr["status_rule"]
    line = kr["judged"][-1].get("expected") if kr["judged"] else None
    assert page["key"] == kr["key"]
    assert f(kr["value"]) == page["value"]
    assert f(kr["baseline"]["value"]) == page["baseline"]
    assert f(line if rule["kind"] == "glide" else rule["on_track_at"]) == page["on_track_at"]
    assert f(rule["tolerance"] if rule["kind"] == "glide" else rule["breached_at"]) == page["breached_at"]
    targets = sorted(kr["targets"], key=lambda t: t["horizon"])
    assert [{"horizon": month_label(t["horizon"]), "value": f(t["value"])} for t in targets] == page["targets"]
    assert (month_label(kr["as_of"]), month_label(kr["baseline"]["as_of"])) == (page["as_of"], page["baseline_as_of"])
    assert STATUS_TEXT[kr["status"]] == page["status"]


@pytest.mark.parametrize("bank", ["cauchy"])
def test_probe_values_in_every_unit_equal_the_pages(bank: str) -> None:
    profile = PROFILES[bank]
    probes = PAGE["probes"][bank]
    assert len(probes) == 288
    wrong = [(p, format_unit(profile, p["unit"], p["value"], p["digits"])) for p in probes]
    assert [w for w in wrong if w[1] != w[0]["text"]] == []


def test_a_missing_value_reads_n_a() -> None:
    assert format_unit(PROFILES["cauchy"], "money", None) == "n/a"


def test_counts_sentence_and_labels() -> None:
    krs = [{"status": s} for s in ("breached", "on_track", "behind", "on_track", "unknown")]
    assert counts_sentence(PROFILES["cauchy"], krs) == "5 key results: 2 on track, 1 behind, 1 breached, 1 not measured"
    assert date_label("2026-10-19", PROFILES["cauchy"]) == "19 Oct 2026"
    assert month_label("2026-09") == "Sep 2026"


def test_rule_sentence_for_a_threshold_and_a_glide() -> None:
    deposits = RESULTS["banks"]["cauchy"]["domains"]["deposits"]["key_results"]
    assert rule_sentence(PROFILES["cauchy"], deposits[0]) == (
        "Judged at Sep 2026: on track at or above €\u00a0-300.000, "
        "breached at or below €\u00a0-900.000, otherwise behind."
    )
    glide = next(kr for kr in deposits if kr["status_rule"]["kind"] == "glide")
    sentence = rule_sentence(PROFILES["cauchy"], glide)
    assert sentence.startswith("Judged ") and "against the straight line from the baseline to the targets" in sentence


@pytest.mark.parametrize(("bank", "domain", "kr", "page"), pairs(), ids=lambda x: x if isinstance(x, str) else "")
def test_the_heading_equals_the_pages(bank: str, domain: str, kr: dict[str, Any], page: dict[str, Any]) -> None:
    """CAU-2214: the page's `headline` (the figure that decided the status) for every key result of the bank."""
    assert headline(PROFILES[bank], kr) == page["headline"]


def test_a_key_result_not_measured_heads_as_the_page_does() -> None:
    kr = {**RESULTS["banks"]["cauchy"]["domains"]["fraud"]["key_results"][0], "value": None, "status": "unknown"}
    assert headline(PROFILES["cauchy"], kr) == f"{kr['title']}: not measured at Sep 2026"
