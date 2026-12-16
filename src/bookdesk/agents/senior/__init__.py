"""
The senior analytical agent and its domain sub-agents (CAU-2162): a question in plain words becomes a
dashboard specification (`bookdesk/dashboards/spec.py`) through `SeniorAnalyst.build`, the
`DashboardBuilder` the pages call. `python -m bookdesk.agents.senior --profile <bank> "question"` runs one
build from the command line.
"""

from bookdesk.agents.senior.analyst import SENIOR, SeniorAnalyst, senior_from_banks
from bookdesk.agents.senior.domains import Domain, DomainAgent, DomainAnswer, bank_domains
from bookdesk.agents.senior.loop import Budget, BuildError
from bookdesk.agents.senior.save import save_build

__all__ = [
    "SENIOR",
    "Budget",
    "BuildError",
    "Domain",
    "DomainAgent",
    "DomainAnswer",
    "SeniorAnalyst",
    "bank_domains",
    "save_build",
    "senior_from_banks",
]
