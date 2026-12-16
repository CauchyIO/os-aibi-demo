"""
Natural language to SQL with a model, over the bank's own schema. The model writes one
read-only SELECT; the SQL guard checks it; DuckDB runs it read-only; the model then writes a
one-line summary that may only use numbers from the rows; a summary the number guard refuses is asked for once more
with the refused figures named, and refused again gives the row count (CAU-2226). The SQL is always returned, so the
reader sees how the answer was produced. When no model is configured the curated list answers. Each step is reported
to the running Ask's sink (bookdesk/genie/steps.py, CAU-2224), which only the panel's polled route sets.

On Databricks this seam can be the Genie space; the prompt below doubles as the draft of the
Genie instructions.
"""

from __future__ import annotations

import logging
import re
import threading

import mlflow
from pydantic import BaseModel

from bookdesk.api_types import GenieAnswer, PageContext, Row
from bookdesk.data import QueryService
from bookdesk.genie.context import with_context
from bookdesk.genie.curated_genie import CuratedGenie, curated_examples
from bookdesk.genie.schema import read_schema, schema_text
from bookdesk.genie.steps import emit
from bookdesk.jsonish import stringify
from bookdesk.model import ModelRequest, ModelService
from bookdesk.model.guards import MAX_ROWS, guard_sql, invented_numbers
from bookdesk.profiles import PROFILES, ProfileKey
from bookdesk.tracing import tag_trace, trace_user

log = logging.getLogger(__name__)

# low-cardinality columns whose values the model should know by name
VALUE_HINTS: list[tuple[str, str]] = [
    ("accounts", "product"),
    ("accounts", "origin"),
    ("loans", "product"),
    ("loans", "collateral_type"),
    ("loans", "rate_type"),
    ("loans", "energy_label"),
    ("loans", "underwritten_by"),
    ("loans", "status_at_window_end"),
    ("customers", "segment"),
    ("customers", "origin"),
    ("transactions", "rail"),
    ("transactions", "category"),
    ("fraud_cases", "fraud_type"),
    ("fraud_cases", "channel"),
    ("fraud_cases", "detected_by"),
    ("fraud_cases", "status"),
    ("interest_rates", "rate_key"),
    ("regions", "region_name"),
    ("partners", "partner_kind"),
    ("insurance_policies", "product"),
]


_WS = re.compile(r"\s+")
# the schema text of one Ask call: every table and column with the data dictionary's comment (CAU-2185); the
# dictionary of either bank fits whole (about 23,600 and 24,800 characters on 2026-10-20,
# `tests/bookdesk/genie/test_schema.py`)
MAX_ASK_SCHEMA_CHARS = 32_000

# the `agent` tag of an Ask trace (bookdesk/tracing.py)
ASK_AGENT = "ask"


class SchemaNotes(BaseModel):
    tables: str
    values: str
    month_from: str
    month_to: str


# room for a long query with CTEs and a note: 1,200 tokens cut a real Cauchy question mid-JSON on acc (2026-10-20)
SQL_REPLY_TOKENS = 4000
# room for the model's thinking before a short summary: claude-sonnet-5-5 thinks by default, and at 200 tokens it
# returned no text or a cut one, so Ask fell back to the row count (CAU-2244, 2026-10-22; about 400 are used, the
# ceiling is Victor's: only the tokens used are billed, and a long thought is never cut)
SUMMARY_TOKENS = 10000
UNREADABLE = "The model's answer could not be read. Ask again, or ask it in smaller steps."
NO_ROWS = "The query returned no rows."


class SqlReply(BaseModel):
    sql: str | None = None
    note: str | None = None


def retry_instruction(summary: str, refused: list[str]) -> str:
    """The second summary's request (CAU-2226): the refused summary, its refused figures by name, and the rule."""
    figures = ", ".join(refused)
    return (
        f"Your summary was: {summary}\n"
        f"It was refused because these figures are not in the rows or the row count: {figures}. "
        "Write it again. Use only figures that appear in the rows or the row count; never compute a difference, a sum "
        "or a share. Or describe the change without a number."
    )


def _record_summary(retry: bool, refused: list[str], refused_again: list[str] | None = None) -> None:
    """On the open span (the `ask` span), whether the summary was asked again and which figures the guard refused;
    never the rows or the summary's text. Nothing when tracing is off."""
    span = mlflow.get_current_active_span()
    if span is None:
        return
    attributes: dict[str, object] = {"summary_retry": retry}
    if refused:
        attributes["summary_rejected_figures"] = refused
    if refused_again:
        attributes["summary_retry_rejected_figures"] = refused_again
    span.set_attributes(attributes)


class ModelGenie:
    def __init__(self, service: QueryService, model: ModelService, curated: CuratedGenie) -> None:
        self.service = service
        self.model = model
        self.curated = curated
        self._notes: dict[ProfileKey, SchemaNotes] = {}
        self._lock = threading.Lock()

    def suggestions(self, profile: ProfileKey) -> list[str]:
        return self.curated.suggestions(profile)

    @mlflow.trace(name="ask", span_type="CHAIN")
    def ask(self, profile: ProfileKey, question: str, context: PageContext | None = None) -> GenieAnswer:
        """`context`, the page the question was asked from (CAU-2215), goes before the question in both prompts' user
        message and nowhere else: never into SQL, never into the number guard's facts."""
        tag_trace(profile, ASK_AGENT, trace_user())
        if self.model.provider == "none":
            return self.curated.ask(profile, question)  # keyword matching has no use for the page
        notes = self._schema(profile)
        system = self._system_prompt(profile, notes)
        base = GenieAnswer(
            question=question,
            sql="",
            summary="",
            rows=[],
            provider="model",
            model=self.model.model,
            matched_question=None,
            note=None,
            suggestions=self.suggestions(profile),
        )
        try:
            reply = self.model.complete_json(
                ModelRequest(
                    system=system,
                    user=with_context(f"Question: {question}", context),
                    json=True,
                    max_tokens=SQL_REPLY_TOKENS,
                ),
                SqlReply,
            ).value
        except Exception as err:  # a cut or malformed structured reply: say so plainly, keep the detail in the log
            log.warning("Ask: unreadable model reply for %s: %s", profile, err)
            return base.model_copy(update={"summary": UNREADABLE})
        if not reply.sql:
            return base.model_copy(
                update={
                    "summary": reply.note or "This question cannot be answered from the tables the desk holds.",
                    "note": reply.note,
                }
            )

        sql = ""
        rows: list[Row] = []
        for attempt in range(2):
            try:
                sql = guard_sql(str(reply.sql))
                # the panel's steps (CAU-2224): the SQL once guarded, before it runs; the rows once in
                emit("sql", sql=sql, note=reply.note)
                emit("running")
                rows = self.service.run_sql(profile, sql)
                emit("rows", rows=rows, row_count=len(rows))
                break
            except Exception as err:
                message = str(err)
                if attempt == 1:
                    return base.model_copy(
                        update={
                            "sql": sql or str(reply.sql),
                            "summary": f"The query failed: {message}",
                            "note": reply.note,
                        }
                    )
                # the panel's steps (CAU-2224): the query failed and the model writes it again, so the SQL step is
                # current again, never "running" a query that already failed
                emit("reading", error=message)
                try:
                    reply = self.model.complete_json(
                        ModelRequest(
                            system=system,
                            user=with_context(
                                f"Question: {question}\n\nYour SQL:\n{reply.sql}\n\nIt failed with: {message}\n\nReturn corrected SQL in the same JSON shape.",
                                context,
                            ),
                            json=True,
                            max_tokens=SQL_REPLY_TOKENS,
                        ),
                        SqlReply,
                    ).value
                except Exception as err:
                    log.warning("Ask: unreadable model retry for %s: %s", profile, err)
                    return base.model_copy(update={"sql": sql or str(reply.sql), "summary": UNREADABLE})
                if not reply.sql:
                    return base.model_copy(
                        update={
                            "summary": reply.note or "The question could not be turned into a query.",
                            "note": reply.note,
                        }
                    )
        summary = self._summarise(profile, question, sql, rows, context)
        return base.model_copy(update={"sql": sql, "rows": rows, "summary": summary, "note": reply.note})

    def _summarise(
        self, profile: ProfileKey, question: str, sql: str, rows: list[Row], context: PageContext | None = None
    ) -> str:
        bank = PROFILES[profile]
        if not rows:
            return NO_ROWS
        sample = stringify(rows[:30])
        truncated = f" The result was capped at {MAX_ROWS} rows." if len(rows) >= MAX_ROWS else ""
        user = f"Question: {question}\nSQL: {sql}\nRows returned: {len(rows)}{truncated}\nFirst rows as JSON: {sample}"
        convention = (
            "thousands with a dot, decimals with a comma, euro as € 1.234"
            if bank.locale == "nl-NL"
            else "thousands with a comma, decimals with a point, dollars as $1,234"
        )
        system = f"You summarise a query result for a banker at {bank.bank_name} in one or two plain sentences, at most 50 words. State the answer with the key figures. Use only numbers that appear in the rows or the row count; never compute or invent a figure. Write numbers in the {bank.locale} convention ({convention}), whole units only; keep the decimals of a rate exactly as the row gives them, with no trailing zero added (0.2 is written 0,2 or 0.2, never 0,20). No preamble, no markdown."
        fallback = f"{len(rows)} {'row' if len(rows) == 1 else 'rows'}; the figures are in the table below."
        # the rows and their count only: a figure the page showed is not evidence (CAU-2215), nor is a refused summary
        facts = f"{sample} {len(rows)}"
        # the summary itself only in the answer, after the number guard (CAU-2224); a retry stays in this step
        emit("summarising")
        try:
            text = self.model.complete(
                ModelRequest(system=system, user=with_context(user, context), max_tokens=SUMMARY_TOKENS)
            ).text.strip()
            refused = invented_numbers(text, facts)
            _record_summary(retry=bool(refused), refused=refused)
            if not refused:
                return text
            # once more, the refused figures named (CAU-2226); the guard and its facts are the same
            log.info("Ask: the summary for %s used figures not in the rows: %s; asking once more", profile, refused)
            again = self.model.complete(
                ModelRequest(
                    system=system,
                    user=with_context(f"{user}\n\n{retry_instruction(text, refused)}", context),
                    max_tokens=SUMMARY_TOKENS,
                )
            ).text.strip()
            refused_again = invented_numbers(again, facts)
            if not refused_again:
                return again
            _record_summary(retry=True, refused=refused, refused_again=refused_again)
            log.info(
                "Ask: the retried summary for %s used figures not in the rows: %s; giving the row count",
                profile,
                refused_again,
            )
            return fallback
        except Exception as err:  # the model failed on the summary or its retry: the row count, and why in the log
            log.warning("Ask: the summary for %s could not be written: %s", profile, type(err).__name__)
            return fallback

    def _schema(self, profile: ProfileKey) -> SchemaNotes:
        with self._lock:
            notes = self._notes.get(profile)
            if notes is None:
                notes = self._load_schema(profile)
                self._notes[profile] = notes
            return notes

    def _load_schema(self, profile: ProfileKey) -> SchemaNotes:
        tables = schema_text(read_schema(self.service, profile), MAX_ASK_SCHEMA_CHARS)
        values: list[str] = []
        for table, column in VALUE_HINTS:
            try:
                rows = self.service.run_sql(
                    profile,
                    f"SELECT DISTINCT {column} AS v FROM {table} WHERE {column} IS NOT NULL ORDER BY 1 LIMIT 30",
                )
                if rows:
                    values.append(f"{table}.{column}: {', '.join(str(r['v']) for r in rows)}")
            except Exception:
                pass  # a column the profile does not have; skip it
        span = self.service.run_sql(profile, "SELECT MIN(month) AS f, MAX(month) AS t FROM account_balances_monthly")
        first = span[0] if span else {}
        return SchemaNotes(
            tables=tables,
            values="\n".join(values),
            month_from=str(first.get("f") or ""),
            month_to=str(first.get("t") or ""),
        )

    def _system_prompt(self, profile: ProfileKey, notes: SchemaNotes) -> str:
        bank = PROFILES[profile]
        examples = "\n\n".join(
            f"Q: {q}\nSQL: {_WS.sub(' ', sql).strip()}" for q, sql in curated_examples(self.curated.for_bank(profile))
        )
        return f"""You turn a banker's question into one DuckDB SQL query over {bank.bank_name}'s book ({bank.country}, {bank.currency}). The data is synthetic and covers {notes.month_from} to {notes.month_to}.

Tables and columns, each with what it means (its grain, unit, allowed values and joins):
{notes.tables}

Known values:
{notes.values}

Conventions:
- month columns are strings like '2026-09'; the month of a DATE or TIMESTAMP d is substr(CAST(d AS VARCHAR), 1, 7)
- balances are month-end in account_balances_monthly.end_balance and loan_balances_monthly.outstanding_balance; "the book" at a month is the sum over that month
- a loan is delinquent when loan_balances_monthly.days_past_due >= 30; an account is open in a month when opened_date <= month end and (closed_date is null or closed_date > month end)
- transactions.amount is signed from the customer's view: negative leaves the account; transactions.category 'outflow_to_competitor' is money moved to another bank
- customers.churned_date is set when the customer left; customers.origin and loans.origin say which acquired bank they came from
- v_monthly_deposits and v_monthly_loans are pre-aggregated views; prefer them for series by product, region, segment or origin
- GROUP BY ALL is allowed; round money to whole units; name output columns in snake_case; order series by month
- one SELECT statement, read-only, at most {MAX_ROWS} rows; no comments, no semicolons

Examples of questions and their SQL:
{examples}

Reply with JSON: {{"sql": "<the query>", "note": "<one line: how you read the question, including any assumption>"}}. If the question cannot be answered from these tables, reply {{"sql": null, "note": "<why, and what could be asked instead>"}}."""
