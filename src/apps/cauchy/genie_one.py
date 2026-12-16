"""Cauchy Bank's Ask beside Genie One (CAU-2218): the comparison off until the demo turns it on, and the preamble its
questions go to Genie One with. The preamble steers Genie One to this bank's data and its Genie space
(`resources/aibi.yml`, `genie_cauchy`); it is an instruction, not a boundary: the user's grants are."""

from __future__ import annotations

from bookdesk.genie.settings import GenieOneSettings

GENIE_ONE = GenieOneSettings(
    compare=False,
    preamble=(
        "Answer only from the Cauchy Bank Book Desk data in catalog book_desk_cauchy (schema cauchy); "
        "prefer the Genie space 'Cauchy Bank · Ask the book'. Amounts are in euros."
    ),
    use_preamble=True,
)
