"""
What a bank declares about Genie One beside its own Ask (CAU-2218), in its folder's `genie_one.py`
(`GENIE_ONE`, read by bookdesk/banks.py): whether `/api/genie/ask` also asks Genie One and returns both
answers (off by default), and the preamble its questions go to Genie One with (on by default).

The preamble is an instruction to Genie One, not a boundary: Genie One reads whatever the asking user's
Unity Catalog grants allow, and the catalog check (bookdesk/genie/checks.py) marks an answer that read
outside the bank's catalog. `GENIE_ONE_COMPARE` and `GENIE_ONE_PREAMBLE` (`on` or `off`) override the
folder for one process: the laptop, a test, an app whose config sets them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

COMPARE_ENV = "GENIE_ONE_COMPARE"
PREAMBLE_ENV = "GENIE_ONE_PREAMBLE"


@dataclass(frozen=True)
class GenieOneSettings:
    # ask Genie One too, and return both answers; off unless the bank's folder or the environment turns it on
    compare: bool = False
    # the instruction each question goes to Genie One with, naming the bank's data and its Genie space
    preamble: str | None = None
    use_preamble: bool = True

    @property
    def mode(self) -> Literal["preamble", "plain"]:
        """How the questions go to Genie One: `preamble` or `plain` (the comparison records it)."""
        return "preamble" if self.use_preamble and self.preamble else "plain"

    def question_for_genie(self, question: str, context_line: str | None = None) -> str:
        """What `genie_ask` receives: the preamble, a blank line and the question; the question alone in plain mode.
        With a page context (CAU-2215) its one line comes right before the question, in either mode."""
        asked = f"{context_line}\n{question}" if context_line else question
        if self.mode == "preamble":
            return f"{self.preamble}\n\n{asked}"
        return asked


def _switch(value: str | None) -> bool | None:
    if value is None:
        return None
    word = value.strip().lower()
    if word in ("on", "true", "1", "yes"):
        return True
    if word in ("off", "false", "0", "no"):
        return False
    raise ValueError(f"expected on or off, got {value!r}")


def effective_settings(declared: GenieOneSettings, env: Mapping[str, str]) -> GenieOneSettings:
    """The folder's declaration with the environment's overrides, when it sets them."""
    compare = _switch(env.get(COMPARE_ENV))
    preamble = _switch(env.get(PREAMBLE_ENV))
    return replace(
        declared,
        compare=declared.compare if compare is None else compare,
        use_preamble=declared.use_preamble if preamble is None else preamble,
    )
