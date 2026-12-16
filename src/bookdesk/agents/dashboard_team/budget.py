"""
The team's caps: one `Budget` per agent, each a child of the build's total (`BUILD_BUDGET`), so an agent
cannot spend the whole build and the build cannot exceed its total whatever its agents do. An agent's
cap holds over every round it runs in. The figures are set from the measured builds (the slice's
§ Live evidence) with room for two rounds of fixes.
"""

from __future__ import annotations

from typing import Literal

from bookdesk.dashboards.spec import BuildBudget

TeamAgent = Literal["interpreter", "sql_engineer", "designer", "reviewer"]
TEAM: tuple[TeamAgent, ...] = ("interpreter", "sql_engineer", "designer", "reviewer")

AGENT_BUDGETS: dict[TeamAgent, BuildBudget] = {
    "interpreter": BuildBudget(max_tool_calls=6, max_input_tokens=80_000, max_output_tokens=8_000),
    "sql_engineer": BuildBudget(max_tool_calls=36, max_input_tokens=380_000, max_output_tokens=20_000),
    "designer": BuildBudget(max_tool_calls=12, max_input_tokens=400_000, max_output_tokens=24_000),
    "reviewer": BuildBudget(max_tool_calls=12, max_input_tokens=160_000, max_output_tokens=12_000),
}
