"""
The page a question was asked from, as text for a prompt (CAU-2215). The Ask panel sends what the page shows (its
title, question, as-of month and every sourced panel's message, subject and saved query); Ask puts it before the
question in the SQL prompt and the summariser, and Genie One gets it as one line before the question when the
comparison is on. It never reaches SQL, and its figures are never evidence: the number guard still reads the rows only.
"""

from __future__ import annotations

from bookdesk.api_types import PageContext


def _panel(message: str, subject: str | None, source: str) -> str:
    return f"- {message}" + (f" ({subject})" if subject else "") + f" [saved query {source}]"


def context_text(context: PageContext) -> str:
    """The block Ask's two prompts carry before the question: what the user is looking at, and how to use it."""
    lines = [f'The user is asking from the page "{context.title}" ({context.path}) of the desk.']
    if context.question:
        lines.append(f"The page asks: {context.question}")
    if context.as_of:
        lines.append(f"Its figures are as of {context.as_of}.")
    if context.panels:
        lines.append("Its panels, each a headline, its subject and the saved query behind it:")
        lines.extend(_panel(p.message, p.subject, p.source) for p in context.panels)
    lines.append(
        "Use the page only to read what the question refers to. The saved query names are the page's, not tables: "
        "query the tables you were given. The page's figures are context, not data: every figure in an answer "
        "comes from the query's rows."
    )
    return "\n".join(lines)


def context_line(context: PageContext) -> str:
    """The same context in one line, which Genie One gets before the question."""
    shown = "; ".join(p.message for p in context.panels)
    parts = [f'Context: the user is looking at the page "{context.title}"']
    if context.as_of:
        parts.append(f", figures as of {context.as_of}")
    if shown:
        parts.append(f", which shows: {shown}")
    return " ".join("".join(parts).split()) + "."


def with_context(user: str, context: PageContext | None) -> str:
    """A prompt's user message with the page before it; the message as it was when there is no context."""
    return user if context is None else f"{context_text(context)}\n\n{user}"
