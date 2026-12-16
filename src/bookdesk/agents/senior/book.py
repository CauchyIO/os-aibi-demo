"""
What the agents know about the bank's book before they query it: the tables and columns with the data
dictionary's comments (`bookdesk/genie/schema.py`, CAU-2185), the values of the low-cardinality columns
(the Ask surface's `VALUE_HINTS`), and the conventions of the data, ported from
`bookdesk/genie/model_genie.py`. Read once per bank and process through the query seam, so the same two
statements run on DuckDB and on the warehouse: the columns of the current schema (DuckDB's `main`, the
bank's schema on Databricks) with their comments, and one `UNION ALL` of the hinted columns. The schema
text goes into every turn's system prompt, so it is capped at `MAX_BOOK_CHARS`.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import dataclass

from bookdesk.data.query_service import QueryService
from bookdesk.genie.model_genie import VALUE_HINTS
from bookdesk.genie.schema import SchemaTable, schema_statement, schema_tables, schema_text
from bookdesk.model.guards import MAX_ROWS
from bookdesk.profiles import ProfileKey

MAX_VALUES = 30
# the schema text in the senior's and a domain analyst's system prompt, sent on every turn of a build: about 5,000
# tokens at most, so the comments are cut to their first sentences where the whole dictionary does not fit
# (`tests/bookdesk/agents/senior/test_book.py` holds a recorded build with them to the budget)
MAX_BOOK_CHARS = 20_000

CONVENTIONS = f"""- month columns are strings like '2026-09'; the month of a DATE or TIMESTAMP d is substr(CAST(d AS STRING), 1, 7)
- balances are month-end in account_balances_monthly.end_balance and loan_balances_monthly.outstanding_balance; "the book" at a month is the sum over that month
- account_balances_monthly.net_flow is money in minus money out in the month, before interest
- a loan is delinquent when loan_balances_monthly.days_past_due >= 30; an account is open in a month when opened_date <= month end and (closed_date is null or closed_date > month end)
- transactions.amount is signed from the customer's view: negative leaves the account; transactions.category 'outflow_to_competitor' is money moved to another bank
- customers.churned_date is set when the customer left; customers.origin and loans.origin say which acquired bank they came from
- v_monthly_deposits and v_monthly_loans are pre-aggregated views; prefer them for series by product, region, segment or origin
- the SQL runs unchanged on DuckDB and on Databricks SQL: unqualified table names, GROUP BY ALL allowed, CAST(x AS STRING), || for concatenation, no engine-specific functions
- round money to whole units; name output columns in snake_case; order series by month
- one SELECT (or WITH ... SELECT), read-only, at most {MAX_ROWS} rows; no comments, no semicolons; parameters as :name"""


@dataclass(frozen=True)
class BookNotes:
    tables: dict[str, SchemaTable]  # table -> its comment and its columns with type and comment, in table order
    values: dict[tuple[str, str], list[str]]  # (table, column) -> its values

    @property
    def columns(self) -> dict[str, list[tuple[str, str]]]:
        """Table -> (column, type) in table order."""
        return {t: [(c.name, c.type) for c in table.columns] for t, table in self.tables.items()}

    def tables_text(self, tables: Iterable[str] | None = None) -> str:
        return schema_text(self.tables, MAX_BOOK_CHARS, tables)

    def values_text(self, tables: Iterable[str] | None = None) -> str:
        keep = set(tables) if tables is not None else None
        return "\n".join(
            f"{t}.{c}: {', '.join(vs)}"
            for (t, c), vs in sorted(self.values.items())
            if vs and (keep is None or t in keep)
        )


def read_book(service: QueryService, profile: ProfileKey) -> BookNotes:
    tables = schema_tables(service.run_sql(profile, schema_statement(service.source)))
    hinted = [(t, c) for t, c in VALUE_HINTS if t in tables and any(col.name == c for col in tables[t].columns)]
    values: dict[tuple[str, str], list[str]] = {}
    if hinted:
        union = " UNION ALL ".join(
            f"SELECT DISTINCT '{t}' AS t, '{c}' AS c, CAST({c} AS STRING) AS v FROM {t} WHERE {c} IS NOT NULL"
            for t, c in hinted
        )
        for r in service.run_sql(profile, f"SELECT t, c, v FROM ({union}) AS hints ORDER BY t, c, v"):
            found = values.setdefault((str(r["t"]), str(r["c"])), [])
            if len(found) < MAX_VALUES:
                found.append(str(r["v"]))
    return BookNotes(tables=tables, values=values)


class BookCache:
    """The notes per bank, read on first use; the schema does not change while a process runs."""

    def __init__(self, service: QueryService) -> None:
        self._service = service
        self._notes: dict[ProfileKey, BookNotes] = {}
        self._lock = threading.Lock()

    def get(self, profile: ProfileKey) -> BookNotes:
        with self._lock:
            notes = self._notes.get(profile)
            if notes is None:
                notes = read_book(self._service, profile)
                self._notes[profile] = notes
            return notes
