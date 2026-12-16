"""
The senior analyst as an MLflow model from code: `mlflow.pyfunc.log_model(python_model=<this file>)`
logs it and `databricks.agents.deploy()` serves the registered version, with no change to the agent.
The analyst is built on the first request from the environment (`DATABRICKS_WAREHOUSE_ID`, the model
key or its secret), so logging needs neither data nor credentials.
"""

import mlflow

from bookdesk.agents.senior.responses import SeniorAgent

AGENT = SeniorAgent()
mlflow.models.set_model(AGENT)
