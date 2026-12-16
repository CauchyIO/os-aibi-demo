"""The stop_apps task (CAU-2254) over a stubbed `WorkspaceClient`: only an app whose compute is ACTIVE is stopped
(a STARTING app refuses a stop, OA-245), every other state the SDK has is left alone, nothing is deleted, started
or deployed, a failed stop keeps the others going and then fails the task naming the app, a clean run ends without
`SystemExit` (OA-078), and the task reads no clock and imports nothing the serverless environment lacks."""

import ast
import builtins
import importlib.util
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from databricks.sdk.errors import PermissionDenied
from databricks.sdk.service.apps import App, ComputeState, ComputeStatus

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TASK = ROOT / "src" / "jobs" / "stop_apps.py"
STOPPED_STATES = {ComputeState.ACTIVE}  # the issue's words as corrected by OA-245, not the task's constant


def load_task() -> ModuleType:
    spec = importlib.util.spec_from_file_location("stop_apps_task", TASK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StubApps:
    """`w.apps`: `list` and `stop` behave, every other method (delete, start, deploy, create, update...) is
    recorded and does nothing, so a test sees any call the task should never make."""

    def __init__(self, apps: list[App], failing: frozenset[str] = frozenset()) -> None:
        self._apps = apps
        self._failing = failing
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def list(self, **kwargs: Any) -> Iterator[App]:
        self.calls.append(("list", ()))
        return iter(self._apps)

    def stop(self, name: str) -> object:
        self.calls.append(("stop", (name,)))
        if name in self._failing:
            raise PermissionDenied(f"User does not have CAN_MANAGE on app {name}")
        return object()  # the SDK's `Wait`, never awaited

    def __getattr__(self, method: str) -> Callable[..., None]:
        def record(*args: Any, **kwargs: Any) -> None:
            self.calls.append((method, args))

        return record

    def stopped(self) -> builtins.list[str]:  # `list` is the stub's method in this class body
        return [args[0] for method, args in self.calls if method == "stop"]


class StubClient:
    """The `WorkspaceClient`: `apps` only; any other service the task reaches for is recorded."""

    def __init__(self, apps: StubApps) -> None:
        self.apps = apps
        self.other: list[str] = []

    def __getattr__(self, service: str) -> Any:
        self.other.append(service)
        return None


def app(name: str, state: ComputeState | None) -> App:
    return App(name=name, compute_status=None if state is None else ComputeStatus(state=state))


def one_app_per_state() -> list[App]:
    """One app in each compute state the SDK has, one with no state and one with no compute status at all."""
    apps = [app(f"app-{state.value.lower()}", state) for state in ComputeState]
    return [*apps, App(name="app-no-state", compute_status=ComputeStatus()), app("app-no-status", None)]


def test_the_sdk_states_are_the_ones_the_issue_names() -> None:
    # a new state in a later SDK fails here first, so it is judged before it is left alone or stopped
    assert {s.value for s in ComputeState} == {
        "ACTIVE",
        "STARTING",
        "STOPPED",
        "STOPPING",
        "ERROR",
        "UPDATING",
        "DELETING",
    }


def test_only_active_apps_are_stopped() -> None:
    apps = StubApps(one_app_per_state())
    results = load_task().stop_apps(StubClient(apps), log=lambda line: None)
    assert apps.stopped() == ["app-active"]
    assert results == {"app-active": None}


@pytest.mark.parametrize("state", list(ComputeState), ids=lambda s: s.value)
def test_each_state_is_stopped_or_left_alone(state: ComputeState) -> None:
    apps = StubApps([app("one", state)])
    load_task().stop_apps(StubClient(apps), log=lambda line: None)
    assert apps.stopped() == (["one"] if state in STOPPED_STATES else [])
    if state not in STOPPED_STATES:  # STARTING, STOPPED, STOPPING, ERROR, UPDATING, DELETING: not touched at all
        assert apps.calls == [("list", ())]


def test_nothing_is_deleted_started_or_deployed() -> None:
    apps = StubApps(one_app_per_state())
    client = StubClient(apps)
    load_task().main([], client=client)
    assert {method for method, _ in apps.calls} == {"list", "stop"}
    assert client.other == []  # no other service of the workspace is reached


def test_a_failed_stop_still_tries_the_others_and_fails_the_task_naming_the_app(
    capsys: pytest.CaptureFixture[str],
) -> None:
    task = load_task()
    apps = StubApps(
        [
            app("foundation-mail-validation-acc", ComputeState.ACTIVE),
            app("book-desk-cauchy", ComputeState.STOPPED),
            app("book-desk-sandbox", ComputeState.ACTIVE),
        ],
        failing=frozenset({"foundation-mail-validation-acc"}),
    )
    with pytest.raises(task.StopAppsError) as raised:
        task.main([], client=StubClient(apps))
    assert apps.stopped() == ["foundation-mail-validation-acc", "book-desk-sandbox"]  # the second still tried
    message = str(raised.value)
    assert message.startswith("foundation-mail-validation-acc: PermissionDenied: ")
    assert "book-desk-sandbox" not in message
    assert not isinstance(raised.value, SystemExit)  # a raised error, so the task fails and the mail fires
    out = capsys.readouterr().out
    assert "stop_apps: book-desk-sandbox: stopped" in out
    assert "stop_apps: done: 1 stopped, 1 failed" in out


def test_a_clean_run_returns_and_names_what_it_stopped(capsys: pytest.CaptureFixture[str]) -> None:
    apps = StubApps([app("book-desk-sandbox", ComputeState.ACTIVE), app("book-desk-cauchy", ComputeState.STOPPED)])
    assert load_task().main([], client=StubClient(apps)) is None
    assert capsys.readouterr().out.splitlines() == [
        "stop_apps: book-desk-sandbox: stopped",
        "stop_apps: done: 1 stopped, 0 failed",
    ]


def test_nothing_running_is_a_clean_run() -> None:
    apps = StubApps([app("book-desk-cauchy", ComputeState.STOPPED)])
    assert load_task().main([], client=StubClient(apps)) is None
    assert apps.calls == [("list", ())]


def test_a_dry_run_lists_and_stops_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    apps = StubApps(one_app_per_state())
    load_task().main(["--dry-run"], client=StubClient(apps))
    assert apps.calls == [("list", ())]
    out = capsys.readouterr().out
    assert "stop_apps: app-active: would stop" in out and "app-starting" not in out


def module_tree() -> ast.Module:
    return ast.parse(TASK.read_text(encoding="utf-8"))


def imported_modules(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_the_task_reads_no_clock() -> None:
    # the window lives only in the jobs' schedules (resources/apps_stop.job.yml)
    tree = module_tree()
    top = {name.split(".")[0] for name in imported_modules(tree)}
    assert not top & {"datetime", "time", "zoneinfo", "calendar"}
    attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not attributes & {"now", "today", "utcnow", "localtime", "gmtime", "monotonic"}


def test_the_task_never_exits_on_success_and_imports_only_what_serverless_has() -> None:
    tree = module_tree()
    calls = {
        node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
    }
    assert not calls & {"exit", "SystemExit", "_exit"}  # OA-078: any SystemExit is a failed task
    top = {name.split(".")[0] for name in imported_modules(tree)}
    assert top - set(sys.stdlib_module_names) == {"databricks"}  # the environment's own SDK, nothing installed
