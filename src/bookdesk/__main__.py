"""`python -m bookdesk`: the platform's command, on the port Databricks Apps route to (DATABRICKS_APP_PORT, 8000).

uvicorn configures only its own loggers, so `bookdesk`'s INFO lines (an Ask summary's refusals and retry, CAU-2226;
the startup line, OA-068) get a handler of their own on stderr, which the Apps log keeps."""

from __future__ import annotations

import logging
import sys

import uvicorn

from bookdesk.config import PORT

LOG_FORMAT = "%(levelname)s %(name)s: %(message)s"


def configure_logging() -> None:
    """`bookdesk` and its modules log at INFO to stderr, once; uvicorn's own configuration leaves them alone."""
    logger = logging.getLogger("bookdesk")
    if any(getattr(h, "bookdesk", False) for h in logger.handlers):
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    handler.bookdesk = True  # type: ignore[attr-defined]
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False  # one line per record, whatever the root logger is given later


def main() -> None:
    configure_logging()
    uvicorn.run("bookdesk.app:create_app", factory=True, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    main()
