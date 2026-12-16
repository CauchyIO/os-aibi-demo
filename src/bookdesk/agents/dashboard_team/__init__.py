"""
The dashboard team (CAU-2184): an interpreter, a SQL engineer, a designer and a reviewer, run by an
orchestrator loop in code (`orchestrator.py`) that routes every review finding to the agent that owns it
and stops on a pass, the budget or no progress. `DashboardTeam` is the app's `DashboardBuilder` when a
model is configured; `python -m bookdesk.agents.dashboard_team --profile <bank> "question"` runs one build.
"""

from bookdesk.agents.dashboard_team.orchestrator import DashboardTeam, TeamBuildError, team_from_banks

__all__ = ["DashboardTeam", "TeamBuildError", "team_from_banks"]
