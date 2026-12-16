import pytest

from bookdesk.banks import bank
from bookdesk.genie import curated_examples, match_question

pytestmark = pytest.mark.unit


def test_matches_a_scripted_question_and_rejects_a_stranger() -> None:
    cauchy = bank("cauchy").questions
    hit = match_question(
        cauchy, "How much of the mortgage book has energy label D or worse, and how much headroom is there?"
    )
    assert hit is not None and hit[0].question.startswith("How much of the mortgage book")
    assert match_question(cauchy, "what is the weather") is None
    assert len(curated_examples(cauchy)) == 6


def test_a_stranger_gets_one_plain_line_and_no_genie() -> None:
    """Without a model a question off the list is answered in one line, naming no Genie space (Victor, 2026-10-20)."""
    from unittest.mock import MagicMock

    from bookdesk.genie.curated_genie import NO_MATCH, CuratedGenie

    service = MagicMock()
    answer = CuratedGenie(service, {"cauchy": bank("cauchy").questions}).ask("cauchy", "what is the weather")
    assert answer.summary == NO_MATCH and "genie" not in NO_MATCH.lower()
    assert answer.sql == "" and answer.suggestions and not service.mock_calls
