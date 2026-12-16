# Scheduled analytical agents and e-mail delivery: what the docs say today

Date: 2026-10-19. Scope: the daily OKR report and dashboard-refresh agent for the Book Desk
(Deposits, Loans, Primary bank, Mortgages, Fraud, Customers), on Azure Databricks, serverless
only, e-mail through Microsoft Graph from a cauchy.io mailbox. Secrets (Unity Catalog secrets)
are covered by a separate note. Every claim below carries a URL and, where it matters, the
sentence the docs use; "unverified" marks what the docs do not say and we did not test.

## Summary

1. Serverless jobs run notebook, Python script, Python wheel, dbt and JAR tasks; there is no Node task and no documented Node runtime, so the scheduled agent is Python or the job calls the app over HTTP.
2. Databricks serves the Claude 5 family today: `databricks-claude-sonnet-5-5`, `-haiku-5-5`, `-opus-5-5`, `-opus-5`, `-sonnet-5`, `-fable-5-1`, plus 4.x; all listed for westeurope/northeurope/swedencentral, Sonnet 5 and Fable with a cross-geo marker.
3. The front door is now Unity Gateway model services (`system.ai.claude-sonnet-5-5`) at `/ai-gateway/mlflow/v1` (OpenAI shape) or `/ai-gateway/anthropic` (native Anthropic Messages shape); `/serving-endpoints/<name>/invocations` still works and our `DatabricksModel` is compatible.
4. Pay-per-token limits for Sonnet 5.5 are 1,000,000 input and 100,000 output tokens per minute and 360,000 queries per hour; a daily batch of six domains needs no provisioned throughput.
5. Agent Bricks Supervisor Agent is now "legacy ... not recommended for new systems"; the code path is MLflow `ResponsesAgent` plus the Agent Bricks CLI (Beta); the Genie One MCP server is GA. None of them refreshes an HTML dashboard on a schedule; our runner stays.
6. The Claude Agent SDK (TS 0.3.303, Python 0.2.168) bundles the Claude Code binary, has first-class subagents, and can point at an Anthropic-format gateway via `ANTHROPIC_BASE_URL`; running it against Databricks' `/ai-gateway/anthropic` is plausible but unverified.
7. Graph `sendMail` with application `Mail.Send` returns 202; inline attachments under 3 MB; 10,000 requests per 10 minutes per mailbox, 30 messages per minute, 10,000 recipients per day.
8. Exchange "RBAC for Applications" scopes `Mail.Send` to one mailbox with four cmdlets and "replaces Application Access Policies"; do not also consent `Mail.Send` in Entra or the scope is void.
9. The e-mail link is `https://<app-name>-<workspace-id>.<region>.databricksapps.com/<route>`; the reader needs `CAN_USE` and must be an account user (not necessarily a workspace user) who signs in through SSO.
10. One decision is open: whether the agent logic moves to a Python wheel in the job or stays in TypeScript inside the app with the job as a trigger.

## What we have today

- `server/agents/runner.ts`: an in-process `AgentRunner` evaluates rule-based `AgentDefinition`s against a `QueryService`, de-duplicates findings in a DuckDB store, writes one HTML report per finding and a digest per run (`server/agents/report.ts`).
- `server/agents/narrator.ts`: a `Narrator` asks the model to rewrite explanation and proposal from the computed figures; `inventedNumbers()` rejects any rewrite that adds a number. One call per new finding, JSON reply, `maxTokens: 2000`.
- `server/agents/scheduler.ts`: a `setInterval` loop (default 1440 min) that runs `runner.runAll(profile)`; the file is not deployed on Databricks.
- `server/model/`: `ModelService` seam; `AnthropicModel` (`@anthropic-ai/sdk` ^0.134.0, default model `claude-sonnet-5-5`); `DatabricksModel` posts OpenAI-style `messages` to `/serving-endpoints/<endpoint>/invocations` with a bearer token, never exercised; `NoModel` otherwise.
- `docs/migration.md` already plans "one Lakeflow job per agent ... running `npm run agents -- --profile <bank>`", which the findings below correct: a serverless job cannot run `npm`.
- No e-mail code exists. `memory-bank/SYSTEM-PATTERNS.md` lists reports as "carried by email, Teams or webhook".

## What the docs say now

### 1. Serverless jobs: task types, Node, environments, schedules, notifications

**Task types.** The Lakeflow task list is: Notebook, Lakeflow Integrations (Beta), Clean Room notebook, Python script, Python wheel, SQL, Pipeline, SQL Alert (Public Preview), Dashboards, Power BI, dbt, dbt platform (Public Preview), JAR, Spark Submit, Run Job, Genie Code (Beta), If/else, For each. There is no app, shell or Node task.
Source: https://docs.databricks.com/aws/en/jobs/configure-task ("Types of tasks" list; "The page does not list any 'app,' 'Model serving,' 'Databricks App,' or arbitrary shell/Node task type").

**Which of those run serverless.** "Serverless compute is supported with the notebook, Python script, dbt, Python wheel, and JAR task types."
Source: https://docs.databricks.com/aws/en/jobs/run-serverless-jobs

**Can a job run TypeScript/Node?** No task type runs Node, and the serverless dependency model is pip-only: dependencies go through the Environment pane "in any format that is valid in a requirements.txt file"; "serverless does not support compute policies or init scripts"; "Databricks Container Services (custom containers) is not supported"; "Maven coordinates are not supported."
Sources: https://docs.databricks.com/aws/en/compute/serverless/dependencies and https://docs.databricks.com/aws/en/compute/serverless/limitations.
Consequence: the agent logic in the job must be Python, or the job must call something that runs Node, which on Databricks means the app (`https://...databricksapps.com`, see question 6) or an AppKit `agents()` endpoint. The reverse direction is documented: the AppKit `jobs()` plugin triggers jobs from the app, "All operations run as the app's service principal", and "client-facing requests are bounded by the Apps platform's 120s reverse-proxy timeout" (local skill `databricks-apps/references/appkit/jobs.md`). Whether the serverless Python environment contains a `node` binary that a `subprocess` could call is not documented; treat as unavailable.

**Environment versions and pinning.** A serverless job task pins its environment through an `environments` entry whose `spec.client` is required: "The `client` field is **required** in the environment `spec`. It specifies the base serverless environment version. Use `"4"` as the value" (local skill `databricks-jobs/references/task-types.md`, § Environments). The release notes say "Environment version 4 is now available in your serverless notebooks and jobs" and "You can now use serverless environment version 5 in your serverless notebooks and jobs", and that each version "includes a specific Python version and a set of Python packages with defined versions".
Source: https://docs.databricks.com/aws/en/release-notes/serverless/
Dependencies are pinned in the same spec: `spec.dependencies: ["pandas==2.0.0", ...]` or a wheel path under `/Volumes/...` (same skill reference). The exact per-version Python and package lists live on a page our fetch could not reach (`.../release-notes/serverless/environment-versions` returned 404); confirm with `databricks bundle validate` on the target workspace.

**Runtime limits.** "Serverless compute has a maximum runtime of 7 days"; "By default there is no query execution timeout"; "UDFs cannot access the internet"; "The working directory is not guaranteed ... Use absolute paths."
Source: https://docs.databricks.com/aws/en/compute/serverless/limitations

**Schedules and time zones.** A cron schedule is `quartz_cron_expression` + `timezone_id` + `pause_status`, e.g. `"0 0 8 * * MON-FRI"` with `timezone_id: "Europe/Paris"` (local skill `databricks-jobs/references/triggers-schedules.md`). The docs add: "You can choose a time zone that observes daylight saving time or UTC"; with a DST zone an hourly job "is skipped or might appear to be delayed by an hour or two"; "Databricks enforces a minimum interval of 10 seconds between subsequent runs". The skill recommends `trigger.periodic` (`interval: 1, unit: DAYS`) when the clock time does not matter and cron when it does.
Source: https://docs.databricks.com/aws/en/jobs/scheduled

**Notifications.** Channels are "Email addresses" and admin-configured "system destinations": Slack, Microsoft Teams, PagerDuty, HTTP webhooks. Events: Start, Success, Failure, Duration warning, Streaming backlog (and maintenance events for continuous jobs). "For each job or task, you can configure a maximum of three system destinations for each notification event type." Slack and Teams content "might change in future releases"; for a fixed schema use a webhook. These are run-status notifications; they cannot carry the OKR summary, which is why the job itself sends the report e-mail.
Source: https://docs.databricks.com/aws/en/jobs/notifications

**Fan-out.** `for_each_task` takes `inputs` (a JSON array or `{{tasks.<key>.values.<name>}}`) with `concurrency` (default 20) and a nested task that reads `{{input}}` (local skill, task-types.md § For Each Task). This is the natural shape for six domains.

### 2. Foundation Model API: Claude endpoints, Azure availability, API shapes, limits, Unity Gateway

**Claude endpoints served today** (supported-models page, "Last updated on Oct 16, 2026"):
`databricks-claude-haiku-5-5`, `databricks-claude-haiku-4-5`, `databricks-claude-sonnet-5-5`, `databricks-claude-sonnet-5`, `databricks-claude-sonnet-4-6`, `databricks-claude-sonnet-4-5`, `databricks-claude-fable-5-1`, `databricks-claude-fable-5`, `databricks-claude-opus-5-5`, `databricks-claude-opus-5`, `databricks-claude-opus-4-8`, `databricks-claude-opus-4-7`, `databricks-claude-opus-4-6`, `databricks-claude-opus-4-5`, `databricks-claude-opus-4-1`.
Note: "Claude Fable 5 and 5.1 require that prompts and responses be retained for 30 days for trust and safety. Customers who opt out cannot use these models."
Source: https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/supported-models
The skill's rule stands: "always list at runtime instead of hard-coding names" with `databricks serving-endpoints list` filtered to `system.ai.*` (local skill `databricks-model-serving/SKILL.md`).

**Azure list.** The Azure "Databricks-hosted inference" page (ms.date 2026-10-13) lists Anthropic Claude Haiku 5.5/4.5, Sonnet 5.5/5/4.6/4.5, Fable 5.1/5, Opus 5/4.8/4.7/4.6/4.5/4.1 (Opus 5.5 is absent from that table but present in the limits table and the region table). "Azure Databricks provides ready-to-use, pay-per-token model services in `system.ai`, such as `system.ai.claude-opus-5`." "Model assets in `system.ai` are listed globally. Seeing a model there does not mean it is available in your workspace."
Source: https://learn.microsoft.com/en-us/azure/databricks/machine-learning/model-serving/foundation-model-overview

**Azure regions.** The region table (updated 2026-10-16) lists for `westeurope`, `northeurope`, `swedencentral` and `switzerlandnorth` the same set: `databricks-claude-sonnet-5-5`, `databricks-claude-sonnet-5`⥂, `-sonnet-4-6`, `-sonnet-4-5`, `-haiku-5-5`, `-haiku-4-5`, `-fable-5-1`⥂, `-fable-5`⥂, `-opus-5`, `-opus-5-5`, `-opus-4-8`, `-opus-4-7`, `-opus-4-6`, `-opus-4-5`, `-opus-4-1`. In `uksouth` every Claude entry carries ⥂; `norwayeast` is "Not supported". The legend for ⥂ was not in the fetched text; the compliance page explains the mechanism: "If your workspace is in a Model Serving region but not a US or EU region, your workspace must be enabled for cross-Geo data processing", and lists Claude Sonnet 5 as a "US-only" model "available in other supported Model Serving regions, including EU regions ... when you enable cross-Geo data processing". So for an EU workspace: Sonnet 5.5, Haiku 5.5 and Opus 5.5 are in-geo; Sonnet 5 and Fable need cross-geo processing.
Sources: https://learn.microsoft.com/en-us/azure/databricks/unity-gateway/model-region-availability and https://learn.microsoft.com/en-us/azure/databricks/machine-learning/foundation-model-apis/compliance

**API shapes.** Three documented ways to call a Claude model service:
- Unified OpenAI-compatible: `base_url="https://<workspace-url>/ai-gateway/mlflow/v1"`, `model="system.ai.claude-sonnet-4-5"`, both `chat.completions.create` and `responses.create` (`/ai-gateway/mlflow/v1/responses`, which "Databricks recommends ... over the MLflow Chat Completions API"). Auth: `-u token:$DATABRICKS_TOKEN` or the OpenAI `api_key`.
  Source: https://learn.microsoft.com/en-us/azure/databricks/ai-gateway/query-model-services
- Native Anthropic Messages: `anthropic.Anthropic(api_key="unused", base_url="https://<ws>/ai-gateway/anthropic", default_headers={"Authorization": f"Bearer {DATABRICKS_TOKEN}"})`, `model="system.ai.claude-sonnet-4-5"`; REST at `https://<workspace_host>/ai-gateway/anthropic/v1/messages`. "Only compatible with Anthropic pay per token foundation models and external models." Structured output "through the `format` field of `output_config`" for `databricks-claude-opus-5-5`, `-sonnet-5-5`, `-haiku-5-5`; the Chat Completions `response_format` parameter "returns HTTP 400" for those models and Fable 5.1. Tool use, streaming and prompt caching are not mentioned on this page; the general query page says prompt caching is "Supported for Databricks-hosted Claude models" via `cache_control`.
  Source: https://docs.databricks.com/aws/en/machine-learning/model-serving/query-anthropic-messages (Oct 13, 2026) and https://docs.databricks.com/aws/en/machine-learning/model-serving/score-foundation-models
- Legacy endpoint path: `POST /serving-endpoints/{name}/invocations` with a `messages` array (what `server/model/databricks-model.ts` does). "The Databricks REST API is OpenAI-compatible and differs from the Anthropic API." The page "recommends Model Services in Unity Gateway as the starting point for LLM calls" and says requests "are routed through Unity Gateway, which lets you apply rate limits, budgets, and guardrails."
  Source: https://docs.databricks.com/aws/en/machine-learning/model-serving/score-foundation-models

**Auth for a job.** "For production, the page recommends machine-to-machine OAuth tokens"; a PAT belonging to a service principal is for testing. A job task running as a service principal can mint its token through the Databricks SDK (`WorkspaceClient().config.authenticate()`); the AppKit variant is in the skill's `off-platform-streaming.md`.

**Rate limits (Azure, Enterprise tier, ms.date 2026-10-13).** "Input tokens per minute (ITPM)", "Output tokens per minute (OTPM)", "Queries per hour". Claude Sonnet 5.5: 1,000,000 ITPM / 100,000 OTPM / 360,000 QPH. Claude Opus 5.5 and Opus 5: the same. Claude Haiku 5.5: 200,000 / 20,000 / 360,000 (lower than Haiku 4.5's 1,000,000 / 100,000). Claude Fable 5.1: 1,000,000 / 100,000 / 360,000. "If `max_tokens` would cause you to exceed OTPM limits, Databricks rejects the request immediately with a 429 error." Payload 4 MB per request; 200 QPS per workspace; model execution 597 seconds per request. "For production applications with sustained usage patterns, Databricks recommends provisioned throughput endpoints"; a 503 "means Foundation Model APIs are temporarily at capacity" and should be retried.
Source: https://learn.microsoft.com/en-us/azure/databricks/machine-learning/foundation-model-apis/limits
Reading: six domains, each a few tool-calling turns of a few thousand tokens, is two orders of magnitude under OTPM. Pay-per-token is right; priority pay-per-token (https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/priority-mode) is the opt-in if a run ever meets 503s; provisioned throughput is not needed.

**Unity Gateway model services.** "A single control plane for model inference, tools, and skills." A model service is "an endpoint that translates and routes inference requests to one or more models"; it is a Unity Catalog securable named `catalog.schema.name`, created through the UI, `POST /api/2.1/unity-catalog/model-services`, `databricks ai-gateway create-model-service`, Terraform or bundles (Beta); "Creating and managing model services with SQL" is not supported. It adds rate limits, inference logging to UC tables, guardrails via service policies, traffic splitting and fallbacks, monthly budgets, and `EXECUTE`/`MANAGE` grants; "Model services use definer's privileges". To use a Databricks-hosted model "without creating a service, you can use a system-provided model service in `system.ai`."
Sources: https://docs.databricks.com/unity-gateway/ and https://docs.databricks.com/ai-gateway/model-services/ (Oct 7–8, 2026)
Relation to `course_ops.gateway.chat` in course-assistant: that is a user-created model service in front of `system.ai.<model>`; the same pattern here would be `bookdesk.gateway.analyst` so the job's rate limit, budget and inference log are ours, and the model behind it can change without touching code. For the demo, `system.ai.claude-sonnet-5-5` directly is enough.

### 3. Agent frameworks on Databricks

**Agent Bricks today.** The concepts page describes Knowledge Assistant and Supervisor Agent as "legacy products that are 'no longer recommended for new agents'", and promotes Genie Agents, Genie One, and "Omnigent: a meta-harness for composing and coordinating multiple agents". The Supervisor Agent page: "Supervisor Agent is a legacy offering and is not recommended for new systems"; it still coordinates "Genie Agents, agent endpoints, Unity Catalog functions, MCP servers, and custom agents", supports "up to 50 agents and tools", includes "a built-in code execution tool (Python, SQL, or shell) that runs in a sandbox with no internet access", and exposes an endpoint; scheduling is not addressed.
Sources: https://docs.databricks.com/agents/concepts/ and https://docs.databricks.com/aws/en/generative-ai/agent-bricks/multi-agent-supervisor

**Code-first path.** "Databricks recommends MLflow `ResponsesAgent` to build agents"; "You can author agents using any framework" by wrapping it in `ResponsesAgent`; "For new agents, Databricks recommends the Agent Bricks CLI". The CLI (`pip install databricks-agentbricks`, Beta, Oct 13, 2026) scaffolds LangGraph or OpenAI Agents SDK templates (`agentbricks init|dev|deploy`), deploys to "the Databricks agent runtime", and attaches tools as MCP services: `system.ai.web_search`, `system.ai.genie_one_mcp`, `system.ai.dbsql`, `system.ai.slack`, `system.ai.github`, a Genie Agent MCP server, UC functions, "a downscoped Unity Catalog sandbox", custom Python tools and external MCP servers. The Claude Agent SDK is not a template. Multi-agent support is "listed as a `ResponsesAgent` benefit" without further guidance; `databricks.agents.deploy()` and the file-based `ResponsesAgent` pattern are in the local `databricks-ml-training/references/genai-agents.md` ("Hand-roll a `ResponsesAgent` only when you need a custom orchestration the supervisor can't express").
Sources: https://docs.databricks.com/aws/en/generative-ai/agent-framework/author-agent, https://docs.databricks.com/aws/en/agents/custom-agents/agent-bricks-cli, https://docs.databricks.com/agents/

**Genie as a tool.** The Genie One MCP server is GA at `https://<workspace-hostname>/ai-gateway/mcp-services/system.ai.genie_one_mcp` with tools `genie_ask`, `genie_poll_response`, `genie_get_query_result`, `genie_cancel_response`; "Service principal authentication is also supported for automated workloads"; the Beta endpoint `/api/2.0/mcp/genie` "is deprecated and will be sunset on October 31, 2026". The per-space Conversation API (`start-conversation` / `get-message`, ~30–120 s per answer) and the Agent Mode API (Beta) are in the local `databricks-genie-agents/references/query-genie-agent.md`.
Source: https://docs.databricks.com/aws/en/agents/mcp-tools/genie-mcp (Oct 16, 2026)

**AppKit's own agents.** The `agents()` beta plugin hosts a tool-using agent inside the app: markdown or code agents under `server/agents/<id>/`, tools from `plugins.analytics.toolkit()` (read-only SQL, "only `SELECT`/`WITH`/`SHOW`/`EXPLAIN`/`DESCRIBE` pass"), sub-agents via `agents: {...}`, a non-streaming `POST /invocations` (OpenAI Responses shape) and a streaming `POST /api/agents/chat`; "tool calls run as the user (OBO)"; backend is a streaming FM endpoint or `DatabricksAdapter.fromSupervisorApi`. Source: local skill `databricks-apps/references/appkit/agents.md`.

**Evaluation.** MLflow 3 GenAI evaluation (`mlflow.genai.evaluate()`, built-in scorers Guidelines/Correctness/Safety/RetrievalGroundedness, custom `@scorer`, trace ingestion into UC tables, MemAlign judge alignment, GEPA `optimize_prompts()`), per the local `databricks-mlflow-evaluation` skill and https://docs.databricks.com/mlflow3/genai/eval-monitor/. "Databricks-managed MLflow provides tracing, evaluation, and monitoring for agents."

**Fit.** Nothing above produces and refreshes an HTML dashboard on a schedule; they are chat-shaped. What they do give us: `system.ai.dbsql` and `system.ai.genie_one_mcp` as ready-made SQL tools for a Python agent, `ResponsesAgent` as the wrapper if we ever want an endpoint, and MLflow tracing/eval for the narrator. Our runner (rules compute, model narrates, guard rejects invented numbers) remains the better fit for a report whose figures must be exact; the "senior analyst + domain sub-agents" layer is one orchestrating call with tool use plus six bounded calls, which is a few hundred lines in either language.

### 4. Claude Agent SDK

**Packages.** `@anthropic-ai/claude-agent-sdk` 0.3.303 (Node ≥18, peers `@anthropic-ai/sdk >=0.93.0`, `zod ^4`, `@modelcontextprotocol/sdk ^1.29`, platform-specific optional packages carry the binary, `claudeCodeVersion` 2.1.303) — https://registry.npmjs.org/@anthropic-ai/claude-agent-sdk/latest. `claude-agent-sdk` 0.2.168 (Python ≥3.10; "The Claude Code CLI is automatically bundled with the package - no separate installation required!") — https://pypi.org/pypi/claude-agent-sdk/json.

**Binary and headless.** "The Agent SDK spawns and supervises a `claude` CLI subprocess that owns a shell, a working directory, and session files on disk." "Both the TypeScript and Python SDKs bundle a native Claude Code binary for most installs, and the spawned CLI needs no separate Node.js install." Exceptions: a Python source distribution (no platform wheel) or `npm ci --omit=optional`. Resources: "1 GiB RAM, 5 GiB disk, and 1 CPU per agent is a reasonable starting point." Headless one-shot pattern: read `TASK_PROMPT`, `query({ prompt, options: { maxTurns: 20 } })`, exit; "No top-level session timeout" so set `maxTurns`.
Sources: https://code.claude.com/docs/en/agent-sdk/hosting and https://code.claude.com/docs/en/agent-sdk/quickstart

**Auth and base URL.** `ANTHROPIC_API_KEY`, or `CLAUDE_CODE_USE_BEDROCK=1`, `CLAUDE_CODE_USE_VERTEX=1`, `CLAUDE_CODE_USE_FOUNDRY=1`, `CLAUDE_CODE_USE_ANTHROPIC_AWS=1`. A gateway: "`ANTHROPIC_BASE_URL` is the variable that points Claude Code at the gateway", credential in `ANTHROPIC_AUTH_TOKEN` ("bearer token") or `ANTHROPIC_API_KEY` ("x-api-key"), rotating credentials via `apiKeyHelper`. "The Agent SDK has no gateway-specific options; it passes environment variables to the Claude Code process it spawns"; in TypeScript `options.env` "replaces the environment entirely. Spread `process.env`". The gateway must speak "Anthropic Messages" at `/v1/messages` (`/v1/messages/count_tokens` optional) and forward `anthropic-beta`/`anthropic-version`; an OpenAI chat-completions endpoint is not among the "API formats". Unrecognised model IDs (gateway aliases) are treated as current models and receive `thinking: {"type": "adaptive"}`, `output_config` and beta fields; if the upstream rejects them, set `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`.
Sources: https://code.claude.com/docs/en/llm-gateway-connect, https://code.claude.com/docs/en/llm-gateway-protocol, https://code.claude.com/docs/en/llm-gateway
Applied to Databricks: `/ai-gateway/anthropic` is an Anthropic Messages endpoint with `Authorization: Bearer <databricks token>`, so `ANTHROPIC_BASE_URL=https://<ws>/ai-gateway/anthropic`, `ANTHROPIC_AUTH_TOKEN=<token>`, `model: "system.ai.claude-sonnet-5-5"` is the documented shape on both sides. Unverified: whether Databricks forwards Claude Code's beta headers and `thinking: adaptive`, whether it serves `/v1/models` (discovery is optional), and whether the bundled binary runs inside a serverless job's sandbox. A 1-token `curl` to `/ai-gateway/anthropic/v1/messages` and one `query()` with `maxTurns: 2` settle both.

**Subagents.** Programmatic `agents: { name: { description, prompt, tools?, model?, maxTurns?, background? ... } }`; "Claude invokes subagents through the `Agent` tool"; "multiple subagents can run concurrently"; each starts with a fresh context and "only its final message returns to the parent"; caps via `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` (default 3), `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` (default 20) and `maxBudgetUsd`/`max_budget_usd`. "Large parallel-subagent fanouts can hit rate limits."
Source: https://code.claude.com/docs/en/agent-sdk/subagents
The SDK's tools are file/shell tools; SQL would come through an MCP server (`system.ai.dbsql`, Genie One MCP) or a custom in-process MCP tool. That is heavier than the Anthropic SDK tool loop we already run in `narrator.ts`.

### 5. Microsoft Graph sendMail

**Token (client credentials).** `POST https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token` with `client_id`, `scope=https://graph.microsoft.com/.default`, `client_secret`, `grant_type=client_credentials`; response `{"token_type":"Bearer","expires_in":3599,"access_token":"..."}`. "`.default` ... tells the Microsoft identity platform that of all the direct application permissions you have configured for your app, the endpoint should issue a token for the ones associated with the resource you want to use." Certificate variant replaces `client_secret` with `client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer` and `client_assertion`. Microsoft recommends MSAL over hand-rolled protocol code.
Source: https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow

**The call.** `POST /users/{id | userPrincipalName}/sendMail` (application permission `Mail.Send`, "Not available" higher), body `{ "message": {...}, "saveToSentItems": false }`, HTML via `"body": {"contentType": "HTML", "content": "..."}`, attachment via `"attachments": [{"@odata.type": "#microsoft.graph.fileAttachment", "name": "...", "contentType": "...", "contentBytes": "<base64>"}]`. "If successful, this method returns `202 Accepted`"; "A `202 Accepted` response code indicates that the request has been accepted; however, it doesn't indicate that the request processing has completed."
Source: https://learn.microsoft.com/en-us/graph/api/user-sendmail

**Sizes.** "If the file size is under 3 MB, do a single POST on the attachments navigation property"; "between 3 MB and 150 MB, create an upload session" (needs `Mail.ReadWrite` and a draft message). Exchange: "The default maximum message size for Microsoft mailboxes is 35 MB for sending and 36 MB for receiving"; admins may set 1–150 MB.
Sources: https://learn.microsoft.com/en-us/graph/outlook-large-attachments and https://learn.microsoft.com/en-us/office365/servicedescriptions/exchange-online-service-description/exchange-online-limits

**Throttling and sending limits.** Outlook: "10,000 API requests in a 10-minute period", "Four concurrent requests", "150 megabytes (MB) upload (PATCH, POST, PUT) in a 5-minute period", each "per app ID and mailbox combination". Exchange Online: "Recipient rate limit 10,000 recipients per day", "Recipient limit Customizable up to 1000 recipients", "Message rate limit 30 messages per minute".
Sources: https://learn.microsoft.com/en-us/graph/throttling-limits and the Exchange limits page above

**Libraries.** `@azure/identity` 4.14.0 (Node ≥22) — https://registry.npmjs.org/@azure/identity/latest; `@microsoft/microsoft-graph-client` 3.0.7 (Node ≥12, last published around September 2023) — https://registry.npmjs.org/@microsoft/microsoft-graph-client/latest; `msal` 1.39.0 (Python ≥3.9) — https://pypi.org/pypi/msal/json. Documented Node pattern: `new ClientSecretCredential(tenant, clientId, secret)` + `new TokenCredentialAuthenticationProvider(credential, { scopes: ['https://graph.microsoft.com/.default'] })` + `Client.initWithMiddleware({ authProvider })`. Python: `msal.ConfidentialClientApplication(client_id, authority=..., client_credential=secret).acquire_token_for_client(scopes=["https://graph.microsoft.com/.default"])` — "Since MSAL Python 1.23, this method automatically looks for token from cache" — then a plain `requests.post(.../sendMail, headers={"Authorization": f"Bearer {token}"}, json=body)`.
Sources: https://learn.microsoft.com/en-us/graph/sdks/choose-authentication-providers and https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens
For one `sendMail` call a day, a 2023-era client library adds nothing: `@azure/identity` (or the token POST itself) plus `fetch` on Node, `msal` plus `requests` on Python.

**Scoping Mail.Send to one mailbox (Exchange RBAC for Applications).** "This feature extends the current RBAC model in Exchange Online and it replaces Application Access Policies. These permission grants are independent of the unscoped grants in Microsoft Entra ID." Steps, as the page gives them:
1. `New-ServicePrincipal -AppId <Client Application ID in AAD> -ObjectId <Service principal object ID in AAD> -DisplayName <name>` — "Don't use the IDs from the App Registrations page, as it shows different values" (use the Enterprise applications page: Application ID = AppId, Object ID = ServiceId).
2. `New-ManagementScope -Name "<scope>" -RecipientRestrictionFilter "<filter>"` (e.g. `PrimarySmtpAddress -eq 'okr-reports@cauchy.io'`).
3. `New-ManagementRoleAssignment -App <ObjectID> -Role "Application Mail.Send" -CustomResourceScope "<scope>"` (`Application Mail.Send` = "Allows the app to send mail as any user without a signed-in user", scoped here).
4. `Test-ServicePrincipalAuthorization -Identity <ObjectID> -Resource <target mailbox>` — "the test command bypasses this cache"; otherwise "Changes to app permissions are subject to cache maintenance that varies between 30 minutes and 2 hours".
Requires Organization Management (Exchange) / Exchange Administrator (Entra). Critical: "The permissions assigned using Application RBAC act in addition to grants you make in Microsoft Entra ID ... the assigned permissions are a union"; so do not also consent `Mail.Send` in Entra, otherwise "the union of an unscoped ... grant from Microsoft Entra and a resource-scoped ... grant in Application RBAC results in no effective resource scoping." The token request still uses `https://graph.microsoft.com/.default`; the token carries no `roles` claim and Exchange authorises from the RBAC assignment. Limit: "up to 10,000 applications per organization".
Source: https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac (ms.date 2025-11-25)

### 6. The link in the e-mail

**URL.** "Databricks automatically assigns each app a unique URL when you create it. The URL follows this format: `https://<app-name>-<workspace-id>.<region>.databricksapps.com`"; "You can't change the URL after you create the app." The deep link is whatever our React router accepts after that host, e.g. `/okr/deposits?as_of=2026-09`; `databricks apps get <app-name> -o json` returns the `url` field (local `databricks-apps/SKILL.md`).
Source: https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/key-concepts (ms.date 2026-09-11)

**Who can open it.** "After deployment, app developers can share an app with users or groups by granting the `CAN_USE` or `CAN_MANAGE` permission on the app instance. Users don't need to belong to the same workspace, but they must be part of the same Azure Databricks account. To share with external users, first sync them into the account using your identity provider." Permissions page: CAN USE "Can run and interact with the app but can't modify or manage it"; organisation-wide sharing gives the "All account users" group CAN USE and "You can grant these users CAN USE access to apps, even if they don't have access to any workspace", but they "must still authenticate through your organization's identity provider". There is no anonymous access. The app sees the reader as `X-Forwarded-Email`, `X-Forwarded-User`, `X-Forwarded-Preferred-Username` (https://docs.databricks.com/aws/en/dev-tools/databricks-apps/http-headers), which is what `/api/whoami` already reads.
Sources: key-concepts page above and https://docs.databricks.com/aws/en/dev-tools/databricks-apps/permissions
Consequence: a prospect outside the Cauchy Databricks account cannot follow the link; for them the e-mail must carry the summary itself (and optionally the HTML report as an attachment under 3 MB), and the link is for Cauchy staff doing the demo.

## Recommended design for this repo

**Job shape.** One Lakeflow job per bank, `okr-daily-<bank>`, in `databricks.yml`: `schedule: { quartz_cron_expression: "0 30 6 ? * MON-FRI", timezone_id: "Europe/Amsterdam", pause_status: UNPAUSED }`, `max_concurrent_runs: 1`, `timeout_seconds: 3600`, `email_notifications.on_failure` to the team, `environments: [{ environment_key: okr, spec: { client: "<pinned>", dependencies: ["anthropic==<pin>", "msal==1.39.0", "requests==<pin>", "databricks-sdk==<pin>", "/Volumes/<catalog>/<schema>/libs/okr_agent-<ver>-py3-none-any.whl"] } }]`. Tasks: (1) `refresh` = `for_each_task` over `["deposits","loans","primary_bank","mortgages","fraud","customers"]`, `concurrency: 6`, nested `python_wheel_task { package_name: okr_agent, entry_point: refresh, parameters: ["--bank", "{{job.parameters.bank}}", "--domain", "{{input}}", "--as-of", "{{job.parameters.as_of}}"] }`; (2) `summarise_and_send` depends on `refresh`, `run_if: ALL_DONE`, same wheel, entry point `digest`. Everything serverless; no classic cluster.

**Language.** Python in the job (the only runtime a serverless task has), with the agent registry kept data-shaped so the TypeScript app and the Python job read the same `config/queries/*.sql` and the same domain definitions. The alternative (job triggers an app endpoint) is below under open questions, not recommended as the default because the 120 s reverse-proxy cap forces a trigger-and-poll protocol and the app must be running at 06:30.

**Model endpoint.** `system.ai.claude-sonnet-5-5` through Unity Gateway. Narrator and sub-agents on Sonnet 5.5; the senior analyst's final synthesis on `system.ai.claude-opus-5-5` if the demo budget allows, otherwise Sonnet. Use the Anthropic Messages path (`base_url=https://<ws>/ai-gateway/anthropic`, `anthropic` Python SDK) so tool-use and `cache_control` behave exactly as locally; keep `DatabricksModel.ts` for the app but point it at `/ai-gateway/mlflow/v1/chat/completions` with the `system.ai.*` name. Token: the job's service principal via `databricks-sdk`. Later, a `bookdesk.gateway.analyst` model service in front of `system.ai.claude-sonnet-5-5` gives us our own budget, rate limit and inference log.

**Agent orchestration.** Hand-rolled, two tiers, in `okr_agent/`:
- *Domain sub-agent* (×6, parallel through `for_each_task`): rules compute the OKR figures from `config/queries/` on the serverless warehouse (same SQL as today), the model gets a read-only SQL tool scoped to that domain's tables plus the computed facts, writes the domain page (HTML to a UC volume `/Volumes/<catalog>/<schema>/reports/<bank>/<domain>/<as_of>.html`), and returns a JSON brief `{headline, movements[], risks[], proposal}` through `dbutils.jobs.taskValues.set`. The number guard from `server/model/guards.ts` is ported verbatim.
- *Senior analyst* (1): reads the six briefs, ranks them, writes the digest page and a 150-word e-mail summary; it may call the same SQL tool for cross-domain checks but writes no new figures the sub-agents did not produce.
- Tracing: `mlflow.anthropic.autolog()` into an experiment linked to a UC schema, so the runs can be evaluated with `mlflow.genai.evaluate()` and the `inventedNumbers` guard can become a `@scorer`.
Not used in v1: Supervisor Agent (legacy), Agent Bricks CLI (chat-shaped, Beta), Claude Agent SDK in the job (binary in a serverless sandbox unverified; use it on the laptop for the dashboard-building work where its file tools and subagents fit).

**Email path.** Task 2 sends one message per recipient (or one with the OKR owners in `toRecipients`) from `okr-reports@cauchy.io`: `msal.ConfidentialClientApplication(...).acquire_token_for_client(["https://graph.microsoft.com/.default"])` with the app registration's client id, tenant id and secret read from Unity Catalog secrets; `POST https://graph.microsoft.com/v1.0/users/okr-reports@cauchy.io/sendMail` with `contentType: "HTML"`, the summary, a button to `https://<app>-<ws-id>.<region>.databricksapps.com/okr/<domain>?as_of=<month>`, and the digest HTML attached when under 3 MB; retry on 429/503 honouring `Retry-After`. Exchange side, once: `New-ServicePrincipal`, `New-ManagementScope` on `PrimarySmtpAddress -eq 'okr-reports@cauchy.io'`, `New-ManagementRoleAssignment -Role "Application Mail.Send"`, `Test-ServicePrincipalAuthorization`; no `Mail.Send` consent in Entra. The same module runs from the laptop (`python -m okr_agent.digest --bank cauchy --send`) with the same secrets from `.env`, which is how we rehearse before the first scheduled run.

```
 06:30 Europe/Amsterdam, Lakeflow job okr-daily-<bank> (serverless, Python wheel)
 ┌───────────────────────────────────────────────────────────────────────────────┐
 │ for_each domain ∈ {deposits, loans, primary_bank, mortgages, fraud, customers} │
 │   ┌───────────── domain sub-agent ─────────────┐                              │
 │   │ rules → figures ──► Claude Sonnet 5.5 ◄── SQL tool (read-only, domain)    │
 │   │ (config/queries)    system.ai via          serverless SQL warehouse       │
 │   │                     /ai-gateway/anthropic   Unity Catalog tables          │
 │   │ number guard ─► HTML page ─► /Volumes/.../reports/<bank>/<domain>/<as_of> │
 │   │               └► brief JSON (taskValues)                                  │
 │   └────────────────────────────────────────────┘                              │
 │ summarise_and_send (ALL_DONE)                                                 │
 │   senior analyst (Sonnet/Opus 5.5): rank briefs → digest HTML + 150-word text │
 │   msal client-credentials ─► Graph POST /users/okr-reports@cauchy.io/sendMail │
 │   HTML body + link https://<app>-<ws>.<region>.databricksapps.com/okr/<dom>   │
 └───────────────────────────────────────────────────────────────────────────────┘
          │ volume + Lakebase findings                      │ reader (CAN_USE, SSO)
          ▼                                                 ▼
   AppKit app (TypeScript) renders pages from the volume; Genie + AI/BI unchanged
```

## Open questions for Victor

1. **Where does the agent logic live?** (a) Python wheel in the job, as above: the runner, guard and narrator are ported, two codebases share SQL and domain config; or (b) TypeScript stays in the app, the job is a 20-line Python task that POSTs to an app route (or the AppKit `agents()` `/invocations`) and polls, accepting the 120 s proxy cap and that the app must be running at 06:30. (a) is the recommendation; (b) keeps one codebase.

    Victor, 2026-10-19: (a); the agents are Python Databricks agents (MLflow `ResponsesAgent` interface, Agent Framework), run inside the app and the jobs first and deployed as an endpoint only when needed; the jobs are Python.

2. Which Azure region is the target workspace in? westeurope/northeurope/swedencentral carry Sonnet 5.5, Haiku 5.5 and Opus 5.5 in-geo; uksouth marks every Claude model for cross-geo routing; norwayeast has none.

    Open action: OA-023 (workspace region).

3. Is a `cauchy.io` mailbox `okr-reports@` (or similar) acceptable, and who holds Exchange Organization Management to run the four cmdlets?

    Victor, 2026-10-19: the mailbox is `bookdesk@cauchy.io`; who holds Exchange Organization Management is OA-030.

4. Recipients: Cauchy staff only (link works) or prospects too (link will not open; the e-mail must stand alone, possibly with the HTML attached)?

    Open action: OA-019 (the daily mail).

5. Opus 5.5 for the senior-analyst synthesis, or Sonnet 5.5 everywhere? (Fable 5.x needs the 30-day retention opt-in and cross-geo in the EU; not proposed.)

    Open action: OA-016 (model tiers).

6. Do we create a `bookdesk.gateway.analyst` model service now (own budget, rate limit, inference log) or call `system.ai.claude-sonnet-5-5` directly for the demo?

    Victor, 2026-10-19: neither now; Claude through the Anthropic API with the key as a Unity Catalog secret; a gateway model service is a later switch behind the same seam.

7. Should the Claude Agent SDK be tried against `/ai-gateway/anthropic` for the laptop-side dashboard-building agent (one curl plus one `query()` test decides it)?

    Victor, 2026-10-19: the dashboard-building harness is Databricks-hosted Python (MLflow `ResponsesAgent`) on the Anthropic API, not a laptop-side Claude Agent SDK; the gateway probe waits for the later switch.

## Sources

Local skills (`/Users/victorkuznetsov/.claude/plugins/cache/claude-plugins-official/databricks/0.2.20/skills/`): `databricks-jobs/SKILL.md`, `references/task-types.md`, `references/triggers-schedules.md`, `references/notifications-monitoring.md`; `databricks-model-serving/SKILL.md`, `references/off-platform-streaming.md`; `databricks-agent-bricks/SKILL.md`, `references/2-supervisor-agents.md`; `databricks-genie-agents/SKILL.md`, `references/query-genie-agent.md`; `databricks-mlflow-evaluation/SKILL.md`; `databricks-ai-functions/references/2-ai-query.md`; `databricks-ml-training/references/genai-agents.md`; `databricks-apps/references/platform-guide.md`, `references/appkit/agents.md`, `references/appkit/jobs.md`.

Databricks docs:
- https://docs.databricks.com/llms.txt
- https://docs.databricks.com/aws/en/jobs/configure-task
- https://docs.databricks.com/aws/en/jobs/run-serverless-jobs
- https://docs.databricks.com/aws/en/jobs/scheduled
- https://docs.databricks.com/aws/en/jobs/notifications
- https://docs.databricks.com/aws/en/compute/serverless/limitations
- https://docs.databricks.com/aws/en/compute/serverless/dependencies
- https://docs.databricks.com/aws/en/release-notes/serverless/
- https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/supported-models
- https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/
- https://docs.databricks.com/aws/en/machine-learning/foundation-model-apis/priority-mode
- https://learn.microsoft.com/en-us/azure/databricks/machine-learning/foundation-model-apis/limits
- https://learn.microsoft.com/en-us/azure/databricks/machine-learning/foundation-model-apis/compliance
- https://learn.microsoft.com/en-us/azure/databricks/machine-learning/model-serving/foundation-model-overview
- https://learn.microsoft.com/en-us/azure/databricks/unity-gateway/model-region-availability
- https://docs.databricks.com/aws/en/machine-learning/model-serving/score-foundation-models
- https://docs.databricks.com/aws/en/machine-learning/model-serving/query-anthropic-messages
- https://learn.microsoft.com/en-us/azure/databricks/ai-gateway/query-model-services
- https://docs.databricks.com/aws/en/ai-gateway/query-model-services-beta
- https://docs.databricks.com/unity-gateway/
- https://docs.databricks.com/ai-gateway/model-services/
- https://docs.databricks.com/agents/concepts/
- https://docs.databricks.com/agents/
- https://docs.databricks.com/aws/en/agents/custom-agents/agent-bricks-cli
- https://docs.databricks.com/aws/en/agents/mcp-tools/genie-mcp
- https://docs.databricks.com/aws/en/generative-ai/agent-bricks/multi-agent-supervisor
- https://docs.databricks.com/aws/en/generative-ai/agent-framework/author-agent
- https://docs.databricks.com/mlflow3/genai/eval-monitor/
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/http-headers
- https://docs.databricks.com/aws/en/dev-tools/databricks-apps/permissions
- https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/key-concepts
- https://learn.microsoft.com/en-us/azure/databricks/dev-tools/databricks-apps/

Anthropic docs:
- https://code.claude.com/docs/en/agent-sdk/overview
- https://code.claude.com/docs/en/agent-sdk/quickstart
- https://code.claude.com/docs/en/agent-sdk/subagents
- https://code.claude.com/docs/en/agent-sdk/hosting
- https://code.claude.com/docs/en/llm-gateway
- https://code.claude.com/docs/en/llm-gateway-connect
- https://code.claude.com/docs/en/llm-gateway-protocol
- https://registry.npmjs.org/@anthropic-ai/claude-agent-sdk/latest
- https://pypi.org/pypi/claude-agent-sdk/json

Microsoft docs and registries:
- https://learn.microsoft.com/en-us/graph/api/user-sendmail
- https://learn.microsoft.com/en-us/graph/outlook-large-attachments
- https://learn.microsoft.com/en-us/graph/throttling-limits
- https://learn.microsoft.com/en-us/office365/servicedescriptions/exchange-online-service-description/exchange-online-limits
- https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac
- https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow
- https://learn.microsoft.com/en-us/graph/sdks/choose-authentication-providers
- https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens
- https://registry.npmjs.org/@azure/identity/latest
- https://registry.npmjs.org/@microsoft/microsoft-graph-client/latest
- https://pypi.org/pypi/msal/json

Not reachable during this research: `docs.databricks.com/aws/en/release-notes/serverless/environment-versions` (404), `docs.databricks.com/aws/en/dev-tools/databricks-apps/app-permissions` (404; the `/permissions` page was used instead), the context7 MCP (authentication expired; npm/PyPI registries used instead).
