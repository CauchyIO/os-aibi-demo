"""Task stop_apps: stop every app in the workspace whose compute is running (CAU-2254).

Two jobs run it (`resources/apps_stop.job.yml`), every hour outside working hours in Europe/Amsterdam: the
window lives only in their schedules, so this file reads no clock. It leaves the Cauchy Bank demo running
and stops an app whose compute is ACTIVE, and never deletes, starts or redeploys one;
any other state (STARTING, STOPPED, STOPPING, ERROR, UPDATING, DELETING) is left alone. A STARTING app is left to the
next hour's run: the platform refuses its stop until it has been starting for 20 minutes ("Cannot stop app ... while
it is actively starting", acc, 2026-10-27, OA-245), and a refused stop would fail the run. One app's failed stop
does not keep the others from being tried; the task then raises, naming each failed app and its error, so the
job's failure mail fires. It runs as the deployer (no `run_as` on the jobs), who must be allowed to stop another
user's app: a workspace admin today. The model is course-assistant's hourly app stop
(`course_assistant.monitoring.guard`: `running_apps`, `stop`, `attempt`, `stop_apps`), without its registry.

Only the serverless environment's own `databricks-sdk` is imported, so the jobs install nothing. On a laptop,
`--dry-run` lists what a run would stop and stops nothing:

    uv run python src/jobs/stop_apps.py --profile aibi-acc --dry-run
"""

import argparse
import functools
from collections.abc import Callable
from typing import Any

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.apps import ComputeState

# The compute state a run stops: the app is running and bills. STARTING is not stopped (the module docstring).
TO_STOP = frozenset({ComputeState.ACTIVE})


class StopAppsError(RuntimeError):
    """One or more apps could not be stopped; the message names each with its error."""


def apps_to_stop(w: Any) -> list[str]:
    """The names of the apps whose compute is ACTIVE, in the listing's order."""
    return [
        app.name
        for app in w.apps.list()
        if app.name
        and app.name != "book-desk-cauchy"
        and app.compute_status is not None
        and app.compute_status.state in TO_STOP
    ]


def attempt(call: Callable[[], object]) -> str | None:
    """None when the call returned, else its error as `<class>: <message>`."""
    try:
        call()
    except Exception as error:  # every app is tried; a failure is reported at the end
        return f"{type(error).__name__}: {error}"
    return None


def stop_apps(w: Any, *, dry_run: bool = False, log: Callable[[str], None] = print) -> dict[str, str | None]:
    """Stop every app `apps_to_stop` names; each name to its error, or None when the stop was accepted.

    The stop is requested and not awaited: the platform takes the app through STOPPING to STOPPED on its own.
    """
    results: dict[str, str | None] = {}
    for name in apps_to_stop(w):
        if dry_run:
            log(f"stop_apps: {name}: would stop")
            continue
        error = attempt(functools.partial(w.apps.stop, name))
        results[name] = error
        log(f"stop_apps: {name}: {'stopped' if error is None else f'failed, {error}'}")
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stop every app whose compute is running.")
    parser.add_argument("--profile", default="", help="the Databricks CLI profile, for a laptop run only")
    parser.add_argument("--dry-run", dest="dry_run", action="store_true", help="list what would stop, stop nothing")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, client: Any | None = None) -> None:
    """One run: stop what is running, print a summary, raise `StopAppsError` if any stop failed."""
    args = parse_args(argv)
    w = client if client is not None else WorkspaceClient(profile=args.profile or None)
    results = stop_apps(w, dry_run=args.dry_run)
    failed = {name: error for name, error in results.items() if error is not None}
    mode = " (dry run, nothing stopped)" if args.dry_run else ""
    print(f"stop_apps: done{mode}: {len(results) - len(failed)} stopped, {len(failed)} failed")
    if failed:
        raise StopAppsError("; ".join(f"{name}: {error}" for name, error in failed.items()))


if __name__ == "__main__":
    # no sys.exit on success: the serverless runner reads any SystemExit, SystemExit(0) included, as a failure
    main()
