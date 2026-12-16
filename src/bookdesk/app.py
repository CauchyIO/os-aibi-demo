"""
The FastAPI app: the API the React client calls, the agent reports, and the built client of the
pinned bank. On Databricks Apps the platform runs `python -m bookdesk` (the bank's app.yaml: uvicorn
on `DATABRICKS_APP_PORT`) in the bank's app folder with `BANK_PROFILE` set; locally one API on 8000
serves every bank under `src/apps/` by header. What a bank is comes from its folder (bookdesk/banks.py).
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from bookdesk.agents import AgentRunner, Narrator, start_scheduler
from bookdesk.agents.dashboard_team import DashboardTeam
from bookdesk.agents.dashboard_team.replay import REPLAY_ENV, ReplayTeam
from bookdesk.api_types import Health, ModelInfo
from bookdesk.banks import Bank, banks, okr_configs, query_catalog
from bookdesk.config import APP_STATE_DB, DATA_OUT_DIR, REPORTS_DIR
from bookdesk.dashboards.builder import AnyDashboardBuilder
from bookdesk.dashboards.builds import BuildRunner
from bookdesk.dashboards.fixture_builder import FixtureDashboardBuilder
from bookdesk.data import (
    DuckDbQueryService,
    QueryCatalog,
    QueryService,
    SavedQuery,
    WarehouseQueryService,
    default_duckdb_paths,
    user_token,
)
from bookdesk.genie import CuratedGenie, GenieService, ModelGenie, effective_settings
from bookdesk.genie.compare import AskComparison
from bookdesk.genie.genie_one import DEADLINE_S, GenieOneClient, genie_one_url, workspace_host
from bookdesk.genie.replay import ReplayGenie, replay_genie, replay_genie_one
from bookdesk.identity import current_identity, read_identity, reset_identity, set_identity
from bookdesk.model import ModelService, create_model_service
from bookdesk.model.tool_use import as_tool_model
from bookdesk.okr import OkrConfigs
from bookdesk.profiles import PROFILE_KEYS, ProfileKey
from bookdesk.routes.agents import agents_router
from bookdesk.routes.analytics import analytics_router
from bookdesk.routes.common import pinned_profile
from bookdesk.routes.dashboards import dashboards_router
from bookdesk.routes.genie import genie_router
from bookdesk.routes.meta import meta_router
from bookdesk.routes.okr import okr_router
from bookdesk.state import DashboardStore, DuckDbStateDb, FindingsStore, SqlFindingsStore, StateDb, open_state_db
from bookdesk.state.build_store import BuildStore
from bookdesk.state.migrate import apply_migrations
from bookdesk.tracing import configure_tracing

log = logging.getLogger(__name__)


@dataclass
class AppContext:
    queries: QueryCatalog
    service: QueryService
    state: StateDb
    store: FindingsStore
    dashboards: DashboardStore
    model: ModelService
    narrator: Narrator
    runner: AgentRunner
    genie: GenieService
    reports_dir: Path
    okr: OkrConfigs
    # the "New dashboard" conversation's builder: the team of four with a model (CAU-2184), the prepared
    # dashboards without one; the routes read it at every build, so a swap needs no new router
    dashboard_builder: AnyDashboardBuilder
    builds: BuildStore  # the background builds and their status lines (CAU-2184)
    # Ask beside Genie One, for the banks whose folder or environment turns it on (CAU-2218)
    compare: AskComparison | None = None

    def close(self) -> None:
        self.service.close()
        self.store.close()
        self.state.close()


def warehouse_locations(env: Mapping[str, str]) -> tuple[dict[ProfileKey, str], dict[ProfileKey, str]]:
    """Where each bank's tables are on Databricks: `book_desk_<bank>.<bank>` unless the env says otherwise."""
    catalogs: dict[ProfileKey, str] = {}
    schemas: dict[ProfileKey, str] = {}
    for key in PROFILE_KEYS:
        catalogs[key] = env.get(f"BOOK_DESK_CATALOG_{key.upper()}") or f"book_desk_{key}"
        schemas[key] = env.get(f"BOOK_DESK_SCHEMA_{key.upper()}") or key
    return catalogs, schemas


def create_query_service(
    queries: QueryCatalog | Mapping[str, SavedQuery], data: Path, env: Mapping[str, str]
) -> QueryService:
    """The warehouse when the platform bound one (DATABRICKS_WAREHOUSE_ID, the sql-warehouse resource), else DuckDB."""
    warehouse_id = env.get("DATABRICKS_WAREHOUSE_ID")
    if warehouse_id:
        catalogs, schemas = warehouse_locations(env)
        return WarehouseQueryService(warehouse_id, catalogs, queries, schemas)
    return DuckDbQueryService(default_duckdb_paths(data), queries)


def create_state_db(state_db: Path | str | None, env: Mapping[str, str]) -> StateDb:
    """An explicit DuckDB file (tests, the CLI's --state-db) wins; else the environment's backend (state/db.py)."""
    if state_db is not None:
        db = DuckDbStateDb.open(state_db)
        apply_migrations(db)
        return db
    return open_state_db(env, APP_STATE_DB)


def create_context(
    data_dir: Path | None = None,
    state_db: Path | str | None = None,
    reports_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> AppContext:
    """Everything the app and the agents CLI share, wired once."""
    configure_tracing()
    e = os.environ if env is None else env
    data = data_dir or DATA_OUT_DIR
    reports = reports_dir or REPORTS_DIR
    served = banks()
    queries = query_catalog()
    okr = okr_configs(queries)
    service = create_query_service(queries, data, e)
    state = create_state_db(state_db, e)
    store = SqlFindingsStore(state)
    model = create_model_service()
    narrator = Narrator(model)
    runner = AgentRunner({key: b.agents for key, b in served.items()}, service, store, reports, narrator)
    curated = CuratedGenie(service, {key: b.questions for key, b in served.items()})
    # on the laptop `ASK_REPLAY` replays the recorded Ask answers for their questions (CAU-2215, genie/replay.py)
    genie = replay_genie(ModelGenie(service, model, curated), lambda m: ModelGenie(service, m, curated), e)
    dashboards = DashboardStore(state)
    compare = create_comparison(genie, served, e)
    return AppContext(
        queries=queries,
        service=service,
        state=state,
        store=store,
        dashboards=dashboards,
        model=model,
        narrator=narrator,
        runner=runner,
        genie=genie,
        reports_dir=reports,
        okr=okr,
        dashboard_builder=dashboard_builder(service, model, queries, okr, served, e, genie),
        builds=BuildStore(state),
        compare=compare,
    )


def genie_one_deadline(env: Mapping[str, str]) -> float:
    """`GENIE_ONE_DEADLINE_S` when it is a positive number; else the default, and a log line (never a failed start)."""
    raw = env.get("GENIE_ONE_DEADLINE_S")
    try:
        value = float(raw) if raw else DEADLINE_S
    except ValueError:
        value = 0.0
    if value <= 0:
        log.warning("GENIE_ONE_DEADLINE_S=%r is not a positive number of seconds; Genie One gets %g s", raw, DEADLINE_S)
        return DEADLINE_S
    return value


def create_comparison(genie: GenieService, served: Mapping[ProfileKey, Bank], env: Mapping[str, str]) -> AskComparison:
    """Ask beside Genie One (CAU-2218): each bank's switch and preamble from its folder, overridden by the environment;
    the workspace host read at the first question, never at start, so the laptop and the tests reach nothing."""
    settings = {key: effective_settings(b.genie_one, env) for key, b in served.items()}
    catalogs, _ = warehouse_locations(env)
    client = GenieOneClient(
        lambda: genie_one_url(workspace_host(env)),
        warehouse_id=env.get("DATABRICKS_WAREHOUSE_ID"),
        deadline_s=genie_one_deadline(env),
    )
    # on the laptop `ASK_REPLAY` also replays Genie One's recorded side of a recorded comparison (CAU-2219)
    return AskComparison(genie, replay_genie_one(client, env), settings, catalogs)


def dashboard_builder(
    service: QueryService,
    model: ModelService,
    queries: QueryCatalog,
    okr: OkrConfigs,
    served: Mapping[ProfileKey, Bank],
    env: Mapping[str, str],
    genie: GenieService | None = None,
) -> AnyDashboardBuilder:
    """
    The team of four when a model can hold a tool conversation; the prepared dashboards without one
    (`MODEL_PROVIDER=none`, and every test). On the laptop only, `DASHBOARD_TEAM_REPLAY` names a folder of
    recorded builds the team replays without a model (the screenshot run, a rehearsal). A small question the team
    answers in the chat goes to `genie`, the app's Ask (CAU-2210); a replay asks a `ModelGenie` over its replayed
    model, so a recorded answer replays too.
    """
    agents = {key: b.agents for key, b in served.items()}
    curated = CuratedGenie(service, {key: b.questions for key, b in served.items()})
    replay = env.get(REPLAY_ENV)
    if replay and not env.get("DATABRICKS_APP_PORT"):
        log.warning("Dashboard builds replay the recordings in %s: no model is called", replay)
        return ReplayTeam(
            Path(replay),
            lambda m: DashboardTeam(service, m, queries, okr, agents, genie=ModelGenie(service, m, curated)),
        )
    if as_tool_model(model) is not None:
        return DashboardTeam(service, model, queries, okr, agents, genie=genie or ModelGenie(service, model, curated))
    return FixtureDashboardBuilder({key: b.dashboards for key, b in served.items()}, queries, okr)


class ForwardedIdentityMiddleware(BaseHTTPMiddleware):
    """
    The signed-in user the platform forwards, kept for the request: the identity for the health
    endpoint, whoami and the dashboards, and the on-behalf-of token for the warehouse driver, so the
    user's queries run as them. Without the headers (locally, a job) the request is nobody's and the
    service principal does the work.
    """

    async def dispatch(self, request: Request, call_next: Callable[[Request], object]) -> Response:
        identity, token = read_identity(request.headers)
        identity_token = set_identity(identity)
        user_token_token = user_token.set(token)
        try:
            response: Response = await call_next(request)  # type: ignore[misc]
            return response
        finally:
            user_token.reset(user_token_token)
            reset_identity(identity_token)


def create_app(context: AppContext | None = None, scheduler: bool | None = None) -> FastAPI:
    ctx = context or create_context()
    pinned = pinned_profile()
    run_scheduler = scheduler if scheduler is not None else os.environ.get("AGENT_SCHEDULER") != "off"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = start_scheduler(ctx.runner) if run_scheduler else None
        log.info(
            "book desk api up (data: %s, state: %s, pinned: %s, model: %s)",
            DATA_OUT_DIR,
            ctx.state.location,
            pinned,
            ctx.model.provider,
        )
        try:
            yield
        finally:
            if stop:
                stop()
            ctx.close()

    app = FastAPI(title="Book Desk", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
    app.state.context = ctx
    app.add_middleware(ForwardedIdentityMiddleware)
    app.include_router(analytics_router(ctx.service), prefix="/api/analytics")
    app.include_router(meta_router(), prefix="/api")
    app.include_router(genie_router(ctx.genie, ctx.compare), prefix="/api/genie")
    app.include_router(agents_router(ctx.runner, ctx.store), prefix="/api/agents")
    app.include_router(okr_router(ctx.okr, ctx.service), prefix="/api/okr")
    served = banks()

    def suggestions(bank: ProfileKey) -> list[str]:
        current = ctx.dashboard_builder
        if isinstance(current, ReplayTeam):
            return current.suggestions(bank)
        return [p.question for p in served[bank].dashboards] if bank in served else []

    app.include_router(
        dashboards_router(
            ctx.dashboards,
            ctx.service,
            lambda: ctx.dashboard_builder,
            ctx.queries,
            ctx.okr,
            ctx.model,
            suggestions,
            ctx.builds,
            BuildRunner(ctx.builds, ctx.dashboards, lambda: ctx.dashboard_builder),
        ),
        prefix="/api/dashboards",
    )

    @app.get("/api/health")
    def health() -> JSONResponse:
        payload = Health(
            ok=True,
            queries=len(ctx.queries),
            source=ctx.service.source,
            profile=pinned,
            model=ModelInfo(provider=ctx.model.provider, model=ctx.model.model),
            identity=current_identity().to_wire(),
            ask_replay=isinstance(ctx.genie, ReplayGenie),
        )
        return JSONResponse(content=payload.model_dump(by_alias=True))

    ctx.reports_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/reports", StaticFiles(directory=str(ctx.reports_dir)), name="reports")

    # a built client is served only when the server is pinned to one bank: the dist/ of its app folder
    dist = banks()[pinned].dist_dir if pinned else None
    if dist and (dist / "index.html").is_file():
        index = dist / "index.html"

        @app.get("/{path:path}", include_in_schema=False)
        def client(path: str) -> Response:
            if path.startswith("api/") or path.startswith("reports/"):
                return JSONResponse(status_code=404, content={"error": "Not found"})
            candidate = (dist / path).resolve() if path else index
            if path and candidate.is_file() and dist in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(index)

    return app
