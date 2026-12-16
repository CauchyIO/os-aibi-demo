"""
A bank, as its app folder declares it: the profile (`profile.json`), the agents it runs
(`agents.py`), its scripted Ask questions (`ask.py`), the dashboards it prepares without a model
(`dashboards.py`), whether Ask is compared with Genie One and the preamble it asks with
(`genie_one.py`, CAU-2218), its OKR configuration (`okr.yaml`) and its own saved queries (`queries/`). The
engine reads these and names no bank itself; `src/apps/<bank>/` in a checkout, the folder the
platform starts in once deployed (bookdesk/config.py, `APP_DIRS`).
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from types import ModuleType

from bookdesk.agents.types import AgentDefinition
from bookdesk.config import APP_DIRS, QUERIES_DIR
from bookdesk.dashboards.prepared import PreparedDashboard
from bookdesk.data.sql_files import QueryCatalog
from bookdesk.genie.curated_genie import CuratedQuestion
from bookdesk.genie.settings import GenieOneSettings
from bookdesk.okr.load import OkrConfigs, load_okr
from bookdesk.profiles import BankProfile, ProfileKey, load_profile


@dataclass(frozen=True)
class Bank:
    profile: BankProfile
    app_dir: Path
    agents: list[AgentDefinition]
    questions: list[CuratedQuestion]
    dashboards: list[PreparedDashboard] = field(default_factory=list)
    genie_one: GenieOneSettings = field(default_factory=GenieOneSettings)

    @property
    def key(self) -> ProfileKey:
        return self.profile.key

    @property
    def okr_file(self) -> Path:
        return self.app_dir / "okr.yaml"

    @property
    def queries_dir(self) -> Path:
        return self.app_dir / "queries"

    @property
    def dist_dir(self) -> Path:
        """The bank's built client (`scripts/build_apps.py`, Vite), which a pinned server serves."""
        return self.app_dir / "dist"


def _module(app_dir: Path, key: str, name: str) -> ModuleType | None:
    """The app folder's `<name>.py`, imported under a name of its own so two banks never collide."""
    path = app_dir / f"{name}.py"
    if not path.is_file():
        return None
    module_name = f"bookdesk_app_{key}.{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def load_bank(app_dir: Path) -> Bank:
    profile = load_profile(app_dir)
    agents_module = _module(app_dir, profile.key, "agents")
    ask_module = _module(app_dir, profile.key, "ask")
    dashboards_module = _module(app_dir, profile.key, "dashboards")
    genie_one_module = _module(app_dir, profile.key, "genie_one")
    agents: list[AgentDefinition] = list(getattr(agents_module, "AGENTS", []))
    questions: list[CuratedQuestion] = list(getattr(ask_module, "QUESTIONS", []))
    dashboards: list[PreparedDashboard] = list(getattr(dashboards_module, "PREPARED", []))
    genie_one = getattr(genie_one_module, "GENIE_ONE", None) or GenieOneSettings()
    if not isinstance(genie_one, GenieOneSettings):
        raise TypeError(f"{app_dir / 'genie_one.py'}: GENIE_ONE must be a GenieOneSettings")
    keys = [a.key for a in agents]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{app_dir / 'agents.py'} lists an agent twice: {keys}")
    return Bank(
        profile=profile, app_dir=app_dir, agents=agents, questions=questions, dashboards=dashboards, genie_one=genie_one
    )


@cache
def banks() -> dict[ProfileKey, Bank]:
    """Every bank this process serves, by key, in the order of `APP_DIRS`."""
    return {bank.key: bank for bank in (load_bank(d) for d in APP_DIRS)}


def bank(key: ProfileKey) -> Bank:
    return banks()[key]


def query_catalog() -> QueryCatalog:
    """The shared queries and each bank's own."""
    return QueryCatalog.load(QUERIES_DIR, {key: b.queries_dir for key, b in banks().items()})


def okr_configs(catalog: QueryCatalog | None = None) -> OkrConfigs:
    """Each bank's OKR configuration, checked against the queries that bank can run."""
    return load_okr({key: b.okr_file for key, b in banks().items()}, catalog or query_catalog())
