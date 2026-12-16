"""`python -m bookdesk` gives `bookdesk`'s INFO lines a handler that uvicorn's logging configuration leaves in place
(CAU-2226: an Ask summary's refusals reach the app log on acc; OA-068)."""

from __future__ import annotations

import io
import logging
import logging.config
import sys
from collections.abc import Iterator

import pytest
import uvicorn.config

from bookdesk import __main__ as entry

pytestmark = pytest.mark.unit


@pytest.fixture
def clean_bookdesk_logger() -> Iterator[logging.Logger]:
    logger = logging.getLogger("bookdesk")
    saved = (list(logger.handlers), logger.level, logger.propagate)
    logger.handlers = []
    try:
        yield logger
    finally:
        logger.handlers, logger.level, logger.propagate = saved[0], saved[1], saved[2]


def test_the_ask_modules_info_lines_reach_stderr_after_uvicorn_configures_its_logging(
    clean_bookdesk_logger: logging.Logger, monkeypatch: pytest.MonkeyPatch
) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    entry.configure_logging()
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)  # what uvicorn.run applies after it
    module = logging.getLogger("bookdesk.genie.model_genie")
    assert module.getEffectiveLevel() == logging.INFO
    module.info("Ask: the summary for %s used figures not in the rows: %s; asking once more", "cauchy", ["9999"])
    assert stream.getvalue() == (
        "INFO bookdesk.genie.model_genie: Ask: the summary for cauchy used figures not in the rows: ['9999']; "
        "asking once more\n"
    )


def test_configuring_twice_adds_one_handler(clean_bookdesk_logger: logging.Logger) -> None:
    entry.configure_logging()
    entry.configure_logging()
    assert len(clean_bookdesk_logger.handlers) == 1
