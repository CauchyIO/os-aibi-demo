"""
Each bank is a folder under src/apps/ over an engine that names no bank (CAU-2158): what the folder
declares, and what the engine and the other bank must not know about it.
"""

import re
from pathlib import Path

import pytest

from bookdesk.banks import banks, load_bank, query_catalog
from bookdesk.config import APPS_DIR, REPO_ROOT

pytestmark = pytest.mark.unit

ENGINE = (REPO_ROOT / "src" / "bookdesk", REPO_ROOT / "src" / "ui")
SHARED = (*ENGINE, REPO_ROOT / "config" / "queries")
# The label dictionary is the one shared place for words (CLAUDE.md), the data's bank terms included (an
# underwriter "cauchy_bank" reads "Cauchy Bank"); it may hold a bank's words, never branch on its key.
LABELS = REPO_ROOT / "src" / "ui" / "lib" / "format.ts"
READS = (".py", ".sql", ".ts", ".tsx", ".yaml")


def _text(roots: tuple[Path, ...], suffixes: tuple[str, ...]) -> dict[Path, str]:
    return {
        p: p.read_text(encoding="utf-8")
        for root in roots
        for p in root.rglob("*")
        if p.suffix in suffixes
        and "__pycache__" not in p.parts
        and "node_modules" not in p.parts
        and "dist" not in p.parts
    }


def test_each_folder_declares_profile_agents_questions_dashboards_okr_and_its_queries() -> None:
    assert sorted(banks()) == sorted(d.name for d in APPS_DIR.iterdir() if (d / "profile.json").is_file())
    for key, bank in banks().items():
        assert bank.app_dir == APPS_DIR / key
        assert (bank.app_dir / "app.yaml").is_file() and bank.okr_file.is_file() and bank.queries_dir.is_dir()
        assert bank.agents and bank.questions
        # the three questions My dashboards suggests, prepared over the bank's own saved queries (CAU-2163)
        assert len(bank.dashboards) == 3
        # loading twice gives two modules of the same content, never one bank's module for the other
        assert [a.key for a in load_bank(bank.app_dir).agents] == [a.key for a in bank.agents]


def test_the_engine_names_no_bank() -> None:
    """No bank key as a string and no bank name in the engine or the shared UI: the folders declare the banks."""
    for path, text in _text(ENGINE, (".py", ".ts", ".tsx", ".css")).items():
        for key, bank in banks().items():
            where = path.relative_to(REPO_ROOT)
            assert not re.search(rf"[=!]==? *[\"']{key}[\"']|[\"']{key}[\"'] *[=!]==?", text), (
                f"{where} branches on {key}"
            )
            if path == LABELS:
                continue
            assert not re.search(rf"[\"']{key}[\"']", text), f"{where} names the bank key {key}"
            assert bank.profile.bank_name not in text, f"{where} names {bank.profile.bank_name}"


def test_a_banks_own_queries_are_read_only_inside_its_folder() -> None:
    catalog = query_catalog()
    shared_code = _text(SHARED, READS)
    for key, own in catalog.by_bank.items():
        others = _text(tuple(APPS_DIR / k for k in catalog.by_bank if k != key), READS)
        for query in own:
            # a read names the key as a string (Python, TypeScript) or as an OKR `query:`; prose may mention it
            pattern = re.compile(rf"[\"']{query}[\"']|query:\s*{query}\b")
            for path, text in {**shared_code, **others}.items():
                assert not pattern.search(text), f"{path.relative_to(REPO_ROOT)} reads {key}'s query {query}"
