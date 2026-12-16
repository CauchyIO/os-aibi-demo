"""
The post-deploy check of CAU-2183's AC3, after `bundle deploy` has created the AI/BI surfaces on acc.

For each bank in `resources/aibi.yml`:

- **Dashboard**: finds the deployed dashboard by its display name, reads its published version
  (`lakeview get-published`) and prints the URL to open in Chrome, one page at a time, for the
  screenshots the issue asks for.
- **Genie space**: finds the space by its title, asks it every sample question of the bank's
  `genie.geniespace.json` in a new conversation, and checks that each answer carries SQL and that
  every table after FROM or JOIN is in `book_desk_<bank>.<bank>`.

It writes nothing but the Genie conversations the questions open, as the profile's user. Run from the
repo root once the deploy is done: `uv run scripts/aibi_genie_check.py --profile aibi-acc`. Prints one
Markdown row per question and exits 1 when a question has no SQL or reads another schema.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_aibi import GENIE_TABLES, HIDDEN_TABLES

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES = REPO_ROOT / "resources" / "aibi.yml"
TABLE = re.compile(r"\b(?:FROM|JOIN)\s+([`\w.]+)", re.IGNORECASE)


def tables_in(sql: str) -> list[str]:
    """Every table after FROM or JOIN, backticks removed; a CTE name reads as a one-part name."""
    return [name.replace("`", "") for name in TABLE.findall(sql)]


def foreign(sql: str, schema: str) -> list[str]:
    """The tables of `sql` outside `schema`. Genie qualifies every table, so a one-part name is a CTE or the
    column of `EXTRACT(x FROM col)`, unless it is one of the bank's own table names left unqualified."""
    known = set(GENIE_TABLES) | set(HIDDEN_TABLES)
    return [t for t in tables_in(sql) if not t.startswith(f"{schema}.") and ("." in t or t in known)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True, help="the Databricks CLI profile of the acc workspace (aibi-acc)")
    args = parser.parse_args(argv)

    from databricks.sdk import WorkspaceClient

    client = WorkspaceClient(profile=args.profile)
    resources: dict[str, Any] = yaml.safe_load(RESOURCES.read_text(encoding="utf-8"))["resources"]
    boards = {d.display_name: d for d in client.lakeview.list()}
    spaces: dict[str, Any] = {}
    token: str | None = None
    while True:
        page = client.genie.list_spaces(page_token=token)
        spaces.update({s.title: s for s in page.spaces or []})
        token = page.next_page_token
        if not token:
            break

    failed = 0
    for key, board_spec in resources["dashboards"].items():
        board = boards.get(board_spec["display_name"])
        if board is None:
            print(f"dashboard {key}: not found ({board_spec['display_name']})")
            failed += 1
            continue
        published = client.lakeview.get_published(str(board.dashboard_id))
        url = f"{client.config.host}/sql/dashboardsv3/{board.dashboard_id}/published"
        print(f"dashboard {key}: {url} (published: {published.display_name})")

    print("| Space | Question | SQL | Tables | Outside the bank's schema |")
    print("|---|---|---|---|---|")
    for key, space_spec in resources["genie_spaces"].items():
        bank = key.removeprefix("genie_")
        schema = f"book_desk_{bank}.{bank}"
        space = spaces.get(space_spec["title"])
        if space is None:
            print(f"| {key} | not found ({space_spec['title']}) | | | |")
            failed += 1
            continue
        built = json.loads((RESOURCES.parent / space_spec["file_path"]).resolve().read_text(encoding="utf-8"))
        for sample in built["config"]["sample_questions"]:
            question = sample["question"][0]
            message = client.genie.start_conversation_and_wait(space.space_id, question)
            sqls = [a.query.query for a in message.attachments or [] if a.query and a.query.query]
            outside = sorted({t for sql in sqls for t in foreign(sql, schema)})
            read = sorted({t for sql in sqls for t in tables_in(sql)})
            ok = bool(sqls) and not outside
            failed += 0 if ok else 1
            answered = "yes" if sqls else "NO"
            print(f"| {key} | {question} | {answered} | {', '.join(read)} | {', '.join(outside) or 'none'} |")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
