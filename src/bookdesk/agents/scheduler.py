"""
In-process scheduler: runs every agent for every bank on an interval. On Databricks each agent's
`schedule` becomes a job and this module is not used.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable

from bookdesk.agents.runner import AgentRunner
from bookdesk.profiles import PROFILE_KEYS, ProfileKey, is_profile_key

log = logging.getLogger(__name__)


def start_scheduler(runner: AgentRunner, interval_minutes: float | None = None) -> Callable[[], None]:
    minutes = interval_minutes if interval_minutes is not None else float(os.environ.get("AGENT_INTERVAL_MIN") or 1440)
    # a server pinned to one bank runs only that bank's agents
    pinned = os.environ.get("BANK_PROFILE")
    profiles: list[ProfileKey] = [pinned] if is_profile_key(pinned) else PROFILE_KEYS
    stopped = threading.Event()
    running = threading.Lock()

    def tick() -> None:
        if not running.acquire(blocking=False):
            return
        try:
            for profile in profiles:
                results = runner.run_all(profile)
                found = sum(len(r.findings) for r in results)
                errors = [f"{r.agent_key}: {r.error}" for r in results if r.error]
                log.info(
                    "[agents] %s: %d new finding(s)%s",
                    profile,
                    found,
                    f"; errors: {'; '.join(errors)}" if errors else "",
                )
        finally:
            running.release()

    def loop() -> None:
        if stopped.wait(3):
            return
        tick()
        while not stopped.wait(max(1.0, minutes) * 60):
            tick()

    thread = threading.Thread(target=loop, name="agent-scheduler", daemon=True)
    thread.start()
    return stopped.set
