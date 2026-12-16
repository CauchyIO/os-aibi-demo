"""
Keeping a build for its owner, as the dashboards design asks of the agent (`docs/research/dashboards-design.md`
§ What the next stories build on): the specification saved as a new dashboard (or as the next version of
the one being edited) written by the agent with its note, its first run as a `build` run, and what the
build's model cost recorded on that run. Any builder's result is kept the same way.
"""

from __future__ import annotations

from bookdesk.dashboards.builder import BuildResult
from bookdesk.dashboards.refresh import refresh_dashboard
from bookdesk.data.query_service import QueryService
from bookdesk.state.dashboard_store import Dashboard, DashboardStore, Run


def save_build(
    store: DashboardStore,
    service: QueryService,
    result: BuildResult,
    actor: str | None = None,
    dashboard_id: str | None = None,
) -> tuple[Dashboard, Run]:
    """Saves the result for `actor` (default: the signed-in user), runs it once and records its cost."""
    spec = result.spec
    if dashboard_id is None:
        dashboard = store.create(spec, "agent", note=result.note, actor=actor)
    else:
        dashboard = store.save_version(dashboard_id, spec, "agent", note=result.note, actor=actor)
    run = refresh_dashboard(store, service, spec.profile, dashboard.dashboard_id, kind="build", actor=actor)
    run = store.record_cost(run.run_id, spec.provenance.model, result.cost.input_tokens, result.cost.output_tokens)
    return dashboard, run
