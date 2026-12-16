import pytest

from bookdesk.agents.report import render_finding
from bookdesk.api_types import Finding, FindingEvidence

pytestmark = pytest.mark.unit


def test_renders_a_self_contained_page_with_the_numbers_and_escapes_html() -> None:
    f = Finding(
        finding_id="f-1",
        profile="cauchy",
        agent_key="x",
        agent_name="Test agent",
        severity="act",
        title="A <b>title</b>",
        explanation="What happened.",
        proposal="Do this.",
        evidence=[FindingEvidence(label="Cases", value="19")],
        rows=[{"a": 1, "b": "two"}],
        query_keys=["q1"],
        detected_at="2026-10-14T00:00:00Z",
        as_of_month="2026-06",
        status="new",
        report_path=None,
        authored_by="rules",
        thread_key="x",
    )
    html = render_finding(f)
    assert "&lt;b&gt;title&lt;/b&gt;" in html
    assert "<b>19</b>" in html
    assert "<code>q1</code>" in html
    assert "<script" not in html
    assert 'class="num">1</td>' in html
