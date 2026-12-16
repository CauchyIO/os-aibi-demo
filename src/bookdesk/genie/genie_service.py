"""
The natural-language seam. A curated matcher answers the scripted demo questions from saved
SQL; with a model, the model writes the SQL. On Databricks this seam can become the Genie space.
Both show the SQL they ran.
"""

from __future__ import annotations

from typing import Protocol

from bookdesk.api_types import GenieAnswer, PageContext
from bookdesk.profiles import ProfileKey


class GenieService(Protocol):
    # `context`: the page the question was asked from (CAU-2215); text for a model's prompt, never SQL
    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> GenieAnswer: ...

    def suggestions(self, profile: ProfileKey) -> list[str]: ...
