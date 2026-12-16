"""
Refreshing a dashboard: every tile's SQL re-run as of the run's month, the results stored as one
`dashboard_runs` row, the oldest runs beyond `KEEP_RUNS` deleted. "Refresh now" (CAU-2163) and the
scheduled job (CAU-2164) call the same function. Tiles run through the `QueryService` seam, so the
DuckDB files in dev and the SQL warehouse on acc (as the signed-in user when a token is forwarded,
as the job's principal in a job) are the same code. A failing tile is recorded with its error class
and does not stop the others; the SQL guard is applied again at every run, not only when saved.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from bookdesk.dashboards.schedule import run_as_of, utc_iso
from bookdesk.dashboards.spec import Tile
from bookdesk.data.query_service import QueryService
from bookdesk.model.guards import guard_sql
from bookdesk.profiles import PROFILES, ProfileKey, is_profile_key
from bookdesk.state.dashboard_store import DashboardStore, Run, RunKind, RunStatus


def run_tile(
    service: QueryService, profile: ProfileKey, tile: Tile, as_of: str, clock: Callable[[], datetime]
) -> dict[str, Any]:
    """One tile's result as stored in `results_json`: rows capped at the tile's `max_rows`, or the error."""
    started = clock()
    parameters = tile.resolved_parameters(as_of)
    try:
        if tile.query_key is not None:
            rows = service.run_query(profile, tile.query_key, parameters)
        else:
            # one row past the cap, so a tile that has more rows than it shows says so
            rows = service.run_sql(profile, guard_sql(tile.sql or "", tile.max_rows + 1), parameters)
    except Exception as err:  # a failed tile is reported, the others still run (CAU-2164)
        return {
            "tile_id": tile.tile_id,
            "ok": False,
            "error_class": type(err).__name__,
            "error": str(err)[:500],
            "parameters": parameters,
            "ran_at": utc_iso(started),
        }
    return {
        "tile_id": tile.tile_id,
        "ok": True,
        "rows": rows[: tile.max_rows],
        "row_count": len(rows),
        "truncated": len(rows) > tile.max_rows,
        "parameters": parameters,
        "ran_at": utc_iso(started),
    }


def refresh_dashboard(
    store: DashboardStore,
    service: QueryService,
    profile: str,
    dashboard_id: str,
    kind: RunKind,
    actor: str | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Run:
    """Re-runs every tile of the dashboard's current version and stores the run; returns it finished."""
    _, version, spec = store.spec_for_run(profile, dashboard_id)
    if not is_profile_key(spec.profile):  # the schema checked it; this narrows the type
        raise ValueError(f"not a declared bank profile: {spec.profile}")
    moment = clock()
    as_of = run_as_of(moment, PROFILES[spec.profile].window_to)
    run = store.start_run(spec.profile, dashboard_id, kind, as_of, actor, version=version)
    t0 = time.monotonic()
    results = [run_tile(service, spec.profile, tile, as_of, clock) for tile in spec.tiles]
    failed = sum(1 for r in results if not r["ok"])
    status: RunStatus = "succeeded" if failed == 0 else "failed" if failed == len(results) else "partial"
    error = None if failed == 0 else f"{failed} of {len(results)} tiles failed"
    return store.finish_run(run.run_id, status, results, error, int((time.monotonic() - t0) * 1000))
