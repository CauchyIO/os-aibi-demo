# Claude dashboards and the frontend stack

Research note for the Book Desk app: what Anthropic's "Claude Dashboards" is, how its journey maps
onto user-built dashboards in our app, and whether the frontend and model-client stack is current.

| | |
|---|---|
| Status | Research, no code changed |
| Date | 2026-10-19 |
| Author | Victor Kuznetsov (research run by Claude Code) |
| Scope | The files read on 2026-10-19, named by their successors after CAU-2158, whose content has changed since (`server/*` was removed by CAU-2165): `src/package.json`, `src/ui/app.tsx`, `src/ui/pages/ask.tsx`, `src/ui/pages/findings.tsx`, `server/model/*`, `server/agents/report.ts`; the Anthropic support and platform docs; npm; the Cauchy `docs-html-report` and `docs-md-to-html` skills |
| Not covered | The Databricks Anthropic-gateway endpoint was read from docs only, not exercised; the Gmail 102 KB clipping figure comes from vendor guides, not Google |

## Summary

1. A Claude dashboard is an artifact made from the "Dashboards" template: the user asks a plain-language question of a connected warehouse (Databricks, Snowflake, BigQuery, Redshift, ClickHouse) or app (Salesforce), Claude writes one SQL query per chart, runs it, and shows each chart with its query and a "last refreshed" time.
2. It is refined by chat ("Add a filter for region"), lives in the Artifacts tab, starts private, is shared by "Share" (anyone at the organisation, named people, or a link if admins allow), and viewers see data through their own access.
3. Anthropic documents no refresh schedule, no email, no alerting; "keeps it current as the data changes" is the only freshness promise, and the launch post positions it for "quick, exploratory questions" that get sent on to Hex, Sigma, Mixpanel and the like.
4. Our mirror: a dashboard is a saved JSON spec (question, tiles, each tile = SQL + chart type + title), built in a conversation with the senior analyst, rendered live by our existing chart, KPI and table components, re-run by the daily job, summarised by the model under the number guard, and emailed as a table-based HTML digest with one link.
5. The stack is current. Every package is on its latest major; the only bumps are patch or minor: `@databricks/appkit-ui` 0.88.0 to 0.88.1, `@anthropic-ai/sdk` 0.134.0 to 0.135.0, `@tanstack/react-query` 5.104.2 to 5.104.4, `lucide-react` 1.57.0 to 1.59.0, `vitest` 5.0.4 to 5.0.5. None has breaking changes.
6. `recharts` is in `package.json` and imported nowhere; AppKit's charts are ECharts 6. Remove it.
7. `@databricks/appkit` (server) is not installed; AppKit documents the two packages as a pair and the migration to Databricks needs it (analytics, genie, on-behalf-of execution). Add it at the same minor as `appkit-ui` when the Databricks phase starts, not before.
8. `claude-sonnet-5-5`, `claude-opus-5-5`, `claude-haiku-5-5` and `claude-fable-5-1` are the four current model IDs; all are pinned snapshots with no date suffix and no `-latest` alias. Our default is valid.
9. Replace the hand-rolled `parseJsonObject` with structured outputs (`client.messages.parse` + `zodOutputFormat`, GA, no beta header, already in the installed SDK) and add a `cache_control` breakpoint on the stable system prompts (512-token minimum on the 5.5 family, reads at 5% of input price).
10. The one design choice for Victor: the saved artefact is a JSON spec rendered by our components (recommended: refreshable, branded, provable, one email renderer) or agent-written HTML (free-form but regenerated whole, no per-chart provenance, a sandboxing problem).

## Claude dashboards

### The journey, step by step

Everything below is from the support article unless marked otherwise; quotations are verbatim.

1. **Prerequisite: connect data.** "Before you create a dashboard, connect the data you want to ask about": either "A data warehouse: Connect your company's data platform, such as Amazon Redshift, BigQuery, ClickHouse, Databricks, or Snowflake" or "Other apps you've connected to Claude: For example, ask for a dashboard of your Salesforce opportunities." Connections are per user and inherit that user's permissions; on Team and Enterprise "an Owner or Primary Owner needs to enable them for the organization" and "Each person still needs to authenticate individually before they can use it" (connectors article).
2. **Create, three entry points.** (a) "Ask Claude for a dashboard in any chat", with the examples "Build a dashboard of this quarter's revenue by region.", "Show weekly signups for the last six months, split by plan.", "Make a dashboard of my open Salesforce opportunities by stage and owner."; (b) "select 'Output' in the message box and choose 'Dashboards.'"; (c) "Go to the 'Artifacts' tab. Select a Dashboards template. Describe the dashboard you want."
3. **What the user is coached to type.** "Say what you want to know, not just what to chart. 'How do this month's signups by channel compare with last month's?' gets you further than 'a signups chart.' If the data lives in a specific table or app, name it."
4. **What is produced.** "A dashboard is an artifact made from the Dashboards template. Claude writes a SQL query for each chart and runs it against your data source. Each chart shows its query, so you can see exactly what it's counting, along with when its data was last refreshed." The launch post adds "You can click any number to see the query behind it, or ask Claude to explain it" (paraphrased by the fetch) and describes the demo: a bike-share dashboard built from a year of ride data, with trip totals, rides per day and rides by hour (the eesel review counts six stat cards and two charts plus a chat pane explaining the findings).
5. **Edit.** Two verbs: "Ask Claude: Ask for changes in the chat, like 'Add a filter for region' or 'Change this to a weekly view.'" and "Check the query: Open a chart's query to see how Claude got the number. If it isn't counting what you meant, tell Claude what to change." There is no direct manipulation of charts described (unlike Docs and Slides, which the Artifacts article says can be edited in place).
6. **Refresh.** Only the per-chart timestamp is documented. The launch post says Claude "keeps it current as the data changes"; the support article says each chart shows "when its data was last refreshed". No refresh button, cadence, schedule or alert is documented, and the release notes have no entry for dashboards at all. Treat refresh as "re-run when opened or asked", unverified.
7. **Schedule.** Not a feature. Claude's scheduled tasks exist in Cowork and Claude in Chrome (release notes 2025-11-24, 2026-02-25, 2026-07-07) but are not connected to dashboards in any page read.
8. **Share.** "Dashboards start private to you. To share one, open it and click 'Share.'" Sharing artifacts: "Artifacts start private to you. Nothing is shared until you share it."; audiences are "Anyone at [your organization's name]", "Anyone with the link" (needs the admin's External sharing switch; recipients need a Claude account), and named invitees (beta; up to 50 outside invitations per artifact, pending ones expire after 30 days); access levels are "Can view", "Commenter", "Can edit". Two constraints matter for dashboards: "Artifacts that connect to your apps or use Claude can't use 'Anyone with the link.'" and "Viewers use their own access. ... If a viewer can't access a data source, that part of the artifact shows an error instead of your data." (admin guide and the sharing text as quoted by the eesel review).
9. **Where it lives.** "Every dashboard you create is saved in the Artifacts tab." and "Everything you make is saved to the Artifacts tab in your Claude sidebar, so you can find it again from any conversation."
10. **Send on.** "Dashboards are made for quick, exploratory questions, like how this week's signups compare with last month's. When a question needs deeper analysis, send the dashboard to another tool and continue there." The launch post names Amplitude, Grafana, Hex, Mixpanel, Omni, Perplexity, PostHog and Sigma, with "Databricks Genie, Looker, monday.com, and Tableau" coming soon, and states "Dashboards work alongside your BI and analytics tools."
11. **Limits.** Artifact storage "has a 20 MB limit per artifact and accepts text only"; usage "counts toward your plan's usage limits, like the rest of your work with Claude"; warehouse compute is billed by the warehouse. No chart, row or query limits are published. The eesel review's observation that there is no semantic layer (each chart's SQL defines its own metric) is the real product risk and the one our app already answers with saved queries.
12. **Plans and admin.** "available in beta on Pro, Max, Team, and Enterprise plans. On Enterprise plans, it's off by default until an owner turns it on in Organization settings > Artifacts." Enterprise owners "can limit it to specific groups with custom roles". Launched 2026-10-08 (launch post, TestingCatalog); Docs, Slides and Design left beta the same day.
13. **Screenshots.** The support article has no content images (the HTML carries only the site logo). The launch post's image is the bike-share dashboard described in step 4.

### Vocabulary Anthropic uses

Use these words in our copy where the meaning is the same.

| Anthropic says | Meaning | Our current word |
|---|---|---|
| dashboard | the saved artefact | report / finding (different thing) |
| Dashboards template, Artifacts tab, Output | the template, the library, the message-box picker | none yet |
| connect your data, data warehouse, connected apps, connector | the source | the bank's book, saved queries |
| "Claude writes the queries", "the query behind it", "Check the query" | SQL per chart, always visible | "SQL that ran" (Ask page) |
| chart, number | a tile | chart, KPI |
| "last refreshed" | per-chart timestamp | "data to September 2026" (window, not refresh) |
| refine, "Ask for changes in the chat" | edit by conversation | none yet |
| Share, "Anyone at [org]", "Anyone with the link", Can view / Commenter / Can edit | audience and access level | none yet |
| "Viewers use their own access" | on-behalf-of execution | `executionIdentity` badge on Ask |
| "send the dashboard to another tool" | export | "Open the report" |
| "quick, exploratory questions" | positioning | "a question in plain words" (Ask lead) |

### Mapping onto our app (one page)

**Screens.**

1. *Ask* becomes *Build*. The existing Ask page already does question, SQL, rows and provenance. Add a "Make this a dashboard" action on any answer, and a second mode where the conversation is with the senior analyst rather than the one-shot SQL writer. The right-hand (or lower) pane is a live preview of the dashboard spec as tiles are added; every tile shows its SQL behind a "Query" disclosure and a "Refreshed" timestamp, exactly as Claude does.
2. *My dashboards* (the Artifacts-tab analogue) is a sidebar group under the user's name: a list of the user's own dashboards plus those shared with them, newest first, with owner, last refreshed and schedule state. Each dashboard has its own route, `/dashboards/:id`.
3. *Dashboard page*: question as the title (the `Page` component's `question` prop already frames pages as questions), one `KpiRow` of number tiles, charts through `src/ui/components/charts.tsx` (month lines and areas, category bars), tables through `RowsTable`, and a docked "Refine" composer that sends an instruction to the analyst with the current spec as context. Actions: Refresh, Schedule, Share, Send (download HTML or PNG), Delete.
4. *Email digest*: one message per schedule run, table-based HTML, with the model's summary, the tiles as a table, and a single link to the dashboard page.

**The agent conversation.** The senior analyst owns the spec. Its tools are: `list_saved_queries` (the `config/queries/*.sql` catalogue, which is our semantic layer), `run_sql` (read-only, checked by `server/model/guards.ts`, limited rows), `add_tile` / `update_tile` / `remove_tile` (write the spec), and `ask_specialist(domain, question)` which runs a domain sub-agent (deposits, loans, mortgages, fraud, retail) with its own system prompt and the same read-only tools, returning text plus candidate tiles. The analyst never writes a figure the SQL did not return; the existing number guard from `narrator.ts` applies to titles and summaries. The transcript is kept with the dashboard so "Refine" continues it.

**The saved artefact: JSON spec, not HTML.** Spec shape (zod, in `shared/`): `{ id, owner, bank, title, question, createdAt, tiles: [{ id, kind: "number" | "line" | "area" | "bar" | "table", title, sql, params, x, series, format, refreshedAt, lastRows }], schedule: { cron, timezone, emailTo } | null, sharing: { scope: "private" | "bank" | "people", people: [] }, transcript }`. Rendering is our components in data mode (the pattern the whole client already uses). Trade-off:

| | JSON spec rendered by our components | Agent-written HTML |
|---|---|---|
| Refresh | re-run each tile's SQL, no model call | regenerate the page with the model, or patch numbers in with fragile string edits |
| Provenance | SQL and timestamp per tile by construction, like Claude's | only if the agent remembers to embed it |
| Brand | the bank's tokens and chart rules for free | the agent must reproduce them every time; drift |
| Email | the same spec renders the digest | a second rendering anyway |
| Safety | no markup from the model reaches the browser | model HTML must be sandboxed (iframe, CSP, no scripts) |
| Freedom | limited to our tile kinds (extendable: donut, heatmap, scatter are in AppKit) | anything |
| Cost | SQL only on refresh | tokens on every refresh |

Recommendation: JSON spec. Offer "Download as HTML" as an export (a snapshot rendered server-side from the spec, reusing `server/agents/report.ts`), which is the Claude "send the dashboard to another tool" step.

**Refresh and schedule semantics.** Opening a dashboard re-runs its tiles and stamps each one (matches "last refreshed"); a Refresh button does the same on demand; the daily job (`server/agents/scheduler.ts` already runs agents on cron per bank) re-runs every scheduled dashboard, stores the new `lastRows`, computes deltas against the previous run, asks the model for a summary under the number guard, and sends the digest. Viewers run queries as themselves on Databricks (AppKit `.asUser(req)`), so a tile a viewer may not query shows an error state, not the owner's numbers, which is Claude's rule too. Storage: a `dashboards` table next to the findings store (DuckDB `app-state.duckdb` locally, Lakebase on Databricks).

**Sharing within a bank.** Scopes: Private (default), Anyone at the bank, Named colleagues. Access: view or edit; only the owner changes sharing or deletes. No public links: the app sits behind Databricks Apps login and the data is per-user anyway. Each bank is its own app, so cross-bank sharing cannot happen by construction.

## Stack currency table

Latest versions are from `npm view` on 2026-10-19; installed versions from `package-lock.json`. Node locally is v24.16.0.

| Package | Ours (installed) | Latest | Breaking or notable between | Action |
|---|---|---|---|---|
| react, react-dom | 19.3.1 | 19.3.1 | none | none |
| react-router | 8.4.0 | 8.4.0 | 8.0.0: ESM-only, `react-router-dom` removed, Node >= 22.22.0, React >= 19.2.7, middleware always on in data mode; 8.4.0 deprecates `createStaticRouter({ branches })`. We use declarative mode (`BrowserRouter`, `Routes`, `Route`, `Link`, `NavLink`, `Navigate`, `useNavigate`, `useParams`, `useLocation`) from `react-router`, which 8.x did not change | none; add `"engines": { "node": ">=22.22" }` so the router's floor is explicit |
| vite | 8.3.4 | 8.3.4 | none | none |
| @vitejs/plugin-react | 6.1.2 | 6.1.2 | none | none |
| tailwindcss, @tailwindcss/vite | 4.3.3 | 4.3.3 | v4 is CSS-first; we have no `tailwind.config.*`, use the Vite plugin and `@import "@databricks/appkit-ui/styles.css"`, which is the current pattern | none |
| @databricks/appkit-ui | 0.88.0 | 0.88.1 (2026-10-15) | patch; bundles echarts 6.0.0, echarts-for-react, lucide-react 0.554.0, tailwind-merge; peer react ^18 or ^19. Deprecated in 0.88: `useServingStream`/`useServingInvoke` (since 0.77.0, use the agents plugin's `useAgentChat`) and the `UserContext` type; we use neither. Our imports (Sidebar*, Alert*, Button, Badge, Select*, Table*, Card*, Empty*, Skeleton, Textarea, Input, Label, LineChart, BarChart, AreaChart) are all exported and current | `npm update @databricks/appkit-ui` |
| @databricks/appkit (server) | not installed | 0.88.1 | AppKit's architecture doc: "AppKit is organized into two main packages", the client "optionally uses `@databricks/appkit-ui`", the server is "built with `@databricks/appkit`". Our local server is Express + DuckDB by design; the Databricks phase needs the server package for analytics, genie and OBO | add at the same minor as appkit-ui when the Databricks phase starts; keep the two in lockstep |
| recharts | 3.10.1 | 3.10.1 | zero imports in `client/`, `server/`, `shared/`, `scripts/`, `tests/`; AppKit charts are ECharts | remove from `package.json` |
| @tanstack/react-query | 5.104.2 | 5.104.4 | patch | `npm update` |
| lucide-react | 1.57.0 | 1.59.0 | minor; appkit-ui ships its own 0.554.0 copy, so two icon sets are bundled; acceptable | `npm update` |
| zod | 4.6.7 | 4.6.7 | none; both Anthropic SDKs peer on zod ^4 | none |
| express | 5.3.0 | 5.3.0 | none | none |
| @anthropic-ai/sdk | 0.134.0 | 0.135.0 (2026-10-15) | 0.135.0: `speed` parameter and `usage.speed`, `between_tools` in model capabilities; 0.134.0: native OpenTelemetry (creates spans if a global tracer provider is registered; disable with `openTelemetry: false` or `ANTHROPIC_OPEN_TELEMETRY=false`), streaming tolerance fixes. No breaking changes listed | `npm update`; decide on OpenTelemetry explicitly |
| @anthropic-ai/claude-agent-sdk | not installed | 0.3.303 (2026-10-18) | see Model client | only if the Agent SDK harness is chosen |
| vitest | 5.0.4 | 5.0.5 | patch | `npm update` |
| playwright-core | 1.64.1 | 1.64.1 | none | none |
| typescript | 7.0.2 | 7.0.2 | none | none |
| tsx | 4.23.15 | 4.23.15 | none | none |
| @duckdb/node-api | 1.5.6-r.1 | 1.5.6-r.1 | none | none |

Nothing we use is deprecated. The one structural note: with `recharts` gone and `@databricks/appkit` absent, the client's chart layer is entirely AppKit's ECharts wrappers, so the dashboard renderer should be built on `src/ui/components/charts.tsx` plus AppKit's `inferChartType` / `getCompatibleChartTypes` rather than on a second charting library.

## Model client

### Current models

From the platform models overview (2026-10-19):

| Model | ID (API, alias, Vertex, Foundry) | Bedrock ID | Price in/out per MTok | Default effort | Retirement not sooner than |
|---|---|---|---|---|---|
| Claude Fable 5.1 | `claude-fable-5-1` | `anthropic.claude-fable-5-1` | $10 / $50 | high | 2027-09-01 |
| Claude Opus 5.5 | `claude-opus-5-5` | `anthropic.claude-opus-5-5` | $4 / $20 | medium | 2027-09-22 |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | `anthropic.claude-sonnet-5-5` | $2 / $10 | high | 2027-09-28 |
| Claude Haiku 5.5 | `claude-haiku-5-5` | `anthropic.claude-haiku-5-5` | from $0.10 / $0.50 | medium | 2027-10-07 |

All four: 1M context, 128K max output, knowledge cutoff June 2026, adaptive thinking (always on for Fable 5.1 and Opus 5.5). On aliases and dates: "Every Claude model ID is a pinned snapshot, including the dateless IDs used from the 4.6 generation on." and "Dateless IDs are their own pinned snapshot; the alias row repeats them." So `claude-sonnet-5-5` is the complete ID; there is no `-latest` and no `-20260xxx` form to pin. Cache reads cost "10% of the base input price (2.5% on Claude Fable 5.1 and Claude Mythos 5.1, 5% on Claude Opus 5.5 and Claude Sonnet 5.5)".

The `claude-api` skill's house default is `claude-opus-5-5` for the main model and the current-generation Sonnet or Haiku for sub-agents and bulk work. Our `DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"` is a legitimate choice for a demo; it is a decision to record, not a bug.

### What in `anthropic-model.ts` should change

1. **Structured outputs instead of `parseJsonObject`.** "The request carries the schema in `output_config.format` with `type: "json_schema"`. SDK helpers set this for you." No beta header; `output_format` is deprecated. TypeScript: "Wrap a Zod schema in `zodOutputFormat()` and pass it to `client.messages.parse()` as `output_config.format`. `zodOutputFormat()` transforms the schema, and `parse()` validates the response and returns the parsed result in `parsed_output`, typed to match the schema." Both are in the installed 0.134.0 (`helpers/zod`, `messages.parse` in `messages.d.ts`). Schema limits that bite: no recursive schemas, no `minimum`/`maximum`/`minLength`, `additionalProperties` must be `false`, array `minItems` only 0 or 1; up to 24 optional parameters and 16 union-typed parameters per request. The compiled grammar is cached for 24 hours; changing `output_config.format` invalidates the prompt cache for that thread, so keep one schema per call site. The `ModelRequest.json` flag becomes `format: zodOutputFormat(schema)` and the "Reply with one JSON object and nothing else." suffix goes.
2. **Prompt caching on the stable prefix.** Top-level `cache_control: { type: "ephemeral" }` "automatically applies the cache breakpoint to the last cacheable block"; or put it on the system block. Minimum 512 tokens on the 5.5 family (shorter prompts silently do not cache); 5-minute TTL by default, `ttl: "1h"` available; writes 1.25x (5m) or 2x (1h), reads 5% on Opus 5.5 and Sonnet 5.5; at most 4 breakpoints. Verify with `usage.cache_read_input_tokens`; carry `cache_creation_input_tokens` and `cache_read_input_tokens` in `ModelResponse`. The schema-and-value-hints system prompt in `model-genie.ts` and the narrator prompts are exactly the stable, repeated prefix this is for.
3. **Handle `stop_reason: "refusal"`.** The 5.5 family returns HTTP 200 with `stop_reason: "refusal"` and a `stop_details` category; today we throw a generic "returned no text". Check `stop_reason` first; for Sonnet 5.5 the server-side `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`) is available on the Claude API only.
4. **Budgets and timeouts.** `max_tokens: 1024` is low for a dashboard spec; the skill's guidance is about 16,000 for non-streaming calls and streaming above that. `timeout: 60_000` is short with adaptive thinking on; raise it or stream and use `finalMessage()`.
5. **Do not send** `thinking: { type: "disabled" }` (400 on Sonnet 5.5; use `between_tools` or lower effort), assistant prefill (400), or `tool_choice: any|tool` (400 on Opus 5.5 and Sonnet 5.5; use `auto` + `strict: true`).

### Databricks as the provider

Databricks exposes the Anthropic Messages protocol directly: base URL `https://<workspace_host>/ai-gateway/anthropic` with `/v1/messages`, models named `system.ai.claude-sonnet-5-5` (also `claude-opus-5-5`, `claude-haiku-5-5`, `claude-fable-5-1`), a Bearer `Authorization` header carrying the Databricks token and a placeholder `api_key`; "only compatible with Anthropic pay per token foundation models and external models"; structured outputs via `output_config.format` are supported for the Opus, Sonnet and Haiku 5.5 endpoints. That means `AnthropicModel` can serve both environments with `baseURL` and `defaultHeaders` swapped, and `DatabricksModel` (chat-completions, unexercised) can be retired once this is verified on the target workspace. Note AppKit's own Model Serving plugin is deprecated in favour of the agents plugin (`DatabricksAdapter.fromModelServing` + `useAgentChat`), which is the chat-streaming surface to use in the client if we want AppKit to own the socket.

### Claude Agent SDK for TypeScript

- Package `@anthropic-ai/claude-agent-sdk`, latest 0.3.303 (2026-10-18); `npm install @anthropic-ai/claude-agent-sdk`; engines `node >= 18`; peers `zod ^4`, `@anthropic-ai/sdk >= 0.93.0`, `@modelcontextprotocol/sdk ^1.29`; licence "SEE LICENSE IN README.md", governed by Anthropic's Commercial Terms.
- It is Claude Code as a library: "The SDK bundles a native Claude Code binary for your platform as an optional dependency such as `@anthropic-ai/claude-agent-sdk-darwin-arm64`." A Databricks App would therefore carry a Linux x64 binary and spawn it per query.
- API: `query({ prompt, options })` returning an async generator; `options.agents: Record<string, AgentDefinition>` with `description`, `prompt`, `tools`, `model` (`'opus' | 'sonnet' | 'haiku' | 'inherit'` or a full ID), `effort`, `maxTurns`, `background`, `skills`, `mcpServers`. Subagents are invoked through the `Agent` tool, run in isolated contexts, in parallel, and nest to depth 3 by default (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`), 20 at a time (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`), with `maxBudgetUsd` as a spend cap.
- Auth: API key. "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK. Use the API key authentication methods described in the Quickstart instead." Bedrock, Vertex and Foundry are supported through the `CLAUDE_CODE_USE_*` switches (env-vars page; not quoted because the fetch truncated before them).
- Custom base URL: `ANTHROPIC_BASE_URL` is "Override the API endpoint to route requests through a proxy or gateway", with `ANTHROPIC_AUTH_TOKEN` as the Bearer credential. The gateway must speak the Anthropic format: "Any gateway that exposes a supported API format works. Anthropic doesn't endorse, maintain, or audit third-party gateway products, and doesn't support routing Claude Code to non-Claude models through any gateway." The Databricks `/ai-gateway/anthropic` endpoint is that format in principle, but model names (`system.ai.…`) and header pass-through are untested with this SDK.

**Harness recommendation.** The senior analyst needs no filesystem, no bash, no editor; it needs five tools and a schema. That is the Messages API with the SDK's tool runner (`client.beta.messages.toolRunner` with `betaZodTool`, nested runners for the domain specialists, `output_config.format` for the spec), which runs on the same client object on both providers, ships no binary, and keeps the loop in our code where the number guard lives. The Agent SDK is the faster prototype if the analyst should also read `config/queries/*.sql` and `docs/` as files and if an Anthropic key is acceptable in the Databricks App. Managed Agents (Anthropic-hosted sessions with scheduled deployments) would give us the schedule for free but cannot reach the warehouse or DuckDB without exposing them as tools; not a fit for a Databricks-hosted demo.

## HTML for email and dashboards

### What survives Outlook and Gmail

- **Outlook for Windows (2007 to 2019 and classic Microsoft 365) renders with Word.** Litmus: "These use Word as the rendering engine" and "Outlook does not support CSS styles for widths and heights" on images; styles on `div` are largely ignored, padding and margins on images are stripped, and background images need VML. Use nested tables with `role="presentation"`, `width`/`height` attributes on images, padding on `td`, `mso-line-height-rule: exactly` for spacers, `<!--[if mso]>` conditionals, and the 96-DPI fix (`OfficeDocumentSettings` with `PixelsPerInch` 96, table widths in CSS pixels).
- **Web fonts do not work in the two clients that matter.** Can I Email, `@font-face`: Gmail desktop "Not supported. Roboto and Google Sans can be used"; Outlook Windows 2007 to 2016 "Buggy", 2019 "Partial", and the fallback ignores the font stack and lands on Times New Roman unless `mso-font-alt` is set. Use a system stack (Segoe UI, Helvetica, Arial, sans-serif) and accept it.
- **Embedded `<style>` is limited; inline the styles that matter.** Can I Email, `<style>`: Gmail desktop "Partial. Not supported inside the <body>." and "The size of the <style> tag is limited to 16 KB."; Gmail apps "Not supported with non Google accounts." (IMAP accounts, which is how many bank staff read mail on a phone); Outlook Windows "Buggy. <style> elements need to be declared before their rules are used." So: a small head `<style>` for media queries and dark mode only, everything load-bearing inline.
- **No flex, no grid, no background images.** `display:flex` is about 83% supported overall but not in Outlook Windows; Gmail "removes the entire `style` attribute or `<style>` tag when a `url()` with a valid image URL is present" (Can I Email, `background-image`), and Outlook Windows needs VML. Tables carry the layout; solid colours only.
- **Size.** Gmail clips messages above about 102 KB (vendor guides, consistent across Litmus-derived sources; Google does not document it). Keep the digest well under 100 KB: no inlined SVG sprite, no base64 images, minified.
- **Images.** Our app URL sits behind Databricks Apps login, so an `<img src>` pointing at the app will not load in a mail client. Either attach charts as CID inline images (rendered to PNG server-side) or, simpler and what the plan says, send numbers as text and tables and leave the charts on the linked page. Always set `alt`, `width` and `height`; Outlook "does not display images by default".
- **Hygiene.** A `text/plain` alternative part, a preheader, `lang` on `html`, 600 to 640 px fixed width, `<meta name="color-scheme" content="light dark">`, one clear link, bank sender identity, no tracking pixels.

### What the Cauchy tooling gives us

- `docs-html-report` is a dispatcher: agree Markdown, send figures to `cauchy:diagram-builder`, send the brief to `cauchy:report-builder`, which renders from `${CLAUDE_PLUGIN_ROOT}/brand` (`template.html`, 18 KB; `icons.svg`, 37 KB; `README.md` with the tokens). `docs-md-to-html` is the deterministic twin: `uv run md_to_html.py --brand … --md … --out …` turns the same Markdown shape (metadata table, `## Summary`, `<!-- tiles: … -->`, `<!-- fold -->`, `<!-- figure: id | caption -->`, tagged blockquotes, status words into pills) into the branded page. `reference/RENDER.md` holds the headless-Chrome screenshot and print-to-PDF commands and the pre-publish checklist.
- **For a dashboard page: reuse the structure, not the brand.** The bank dashboards must wear the bank's own colours (Cauchy orange) from `src/apps/<bank>/ui/skin.css`, never Cauchy's Flame Pea, so `template.html` is the wrong skin. What transfers: the header lockup with a metadata `dl`, the `.tile` row with `font-variant-numeric: tabular-nums`, `.scroll-x` tables with `td.num`, `.callout` and `details.fold`, `figure`/`figcaption` with `role="img"` and `aria-label` on charts, the print CSS, and the RENDER.md check (screenshot at 1280 and 390, no horizontal scroll, one accent). Our `server/agents/report.ts` already follows most of this; a dashboard HTML export should extend it, not fork it.
- **For an email body: nothing in the template is email-safe.** It loads Nunito from Google Fonts, uses CSS variables, `clamp()`, grid, `details`, an external sprite and head styles over 16 KB. Transcribe the tokens (surface, ink, rule, accent, spacing scale, type sizes) into inline styles on a table-based template per bank, and keep `md_to_html.py` for Cauchy-branded documents such as this one. `report.ts`'s own CSS (`:root` variables, grid `.evidence`, `@media print`) is browser-only too; the digest needs its own renderer, `server/mail/digest.ts`, reading the same dashboard spec.

## Open questions for Victor

1. **Artefact format.** JSON spec rendered by our components (recommended) or agent-written HTML? This decides the renderer, the refresh path, the email and the sandboxing work.

    Victor, 2026-10-19: a JSON specification rendered by the app's own components (the project description, "Dashboards").

2. **Harness.** Messages API + tool runner on `@anthropic-ai/sdk` (recommended; same client against Anthropic and the Databricks `/ai-gateway/anthropic` endpoint) or the Claude Agent SDK (native subagents, but a bundled Claude Code binary inside a Databricks App and an Anthropic key in the app's environment)?

    Victor, 2026-10-19: the harness is Databricks-hosted Python on the MLflow `ResponsesAgent` interface (Agent Framework), calling Claude through the Anthropic API; neither TypeScript option applies after the Python port (CAU-2165).

3. **Models.** Keep `claude-sonnet-5-5` as the analyst, or Opus 5.5 for the analyst and Sonnet 5.5 for the specialists, with Haiku 5.5 for the daily summaries? Record it in SYSTEM-PATTERNS § Decisions either way.

    Open action: OA-016 (model tiers).

4. **Refresh on open.** Should opening a dashboard re-run its SQL (fresh, costs warehouse time on every view) or show the last scheduled run with a Refresh button (cheap, stale between runs)? Claude's behaviour is undocumented; the demo script should pick one.

    Open action: OA-017 (refresh on open).

5. **Viewer identity.** On Databricks, do tiles run as the viewer (Claude's rule, needs table grants per demo user) or as the app's service principal (simpler, one grant)? Locally there is no difference.

    Open action: OA-018 (on-behalf-of scope).

6. **Email channel.** Databricks Apps has no outbound mail; which sender (SES, Microsoft Graph, a Lakeflow job notification, or "email" shown as an in-app preview for the demo)? Images by CID or none?

    Victor, 2026-10-19: Microsoft Graph from the shared mailbox `bookdesk@cauchy.io`; what the mail carries and whether images go inline is OA-019.

7. **Sharing scopes.** Private, anyone at the bank, named colleagues; view or edit. Is "edit" needed at all for the demo, or is "duplicate" enough?

    Open action: OA-020 (sharing scopes).

8. **Housekeeping.** Remove `recharts`; `npm update` the five patch and minor bumps; add `engines.node >= 22.22`; decide on OpenTelemetry (`openTelemetry: false` unless we wire an exporter); add `@databricks/appkit` only when the Databricks phase starts.

    Open action: OA-021 (client housekeeping).

9. **Naming.** Call them "dashboards" (Anthropic's word, instantly understood) even though the app's voice is "desk" and "book"? The copy table above assumes yes.

    Victor, 2026-10-19: the project description calls them dashboards ("builds and schedules their own dashboard"); the copy table stands.

10. **Databricks Anthropic endpoint.** Verify on the target workspace that `/ai-gateway/anthropic` accepts `output_config.format` and `cache_control` for `system.ai.claude-sonnet-5-5` before retiring `DatabricksModel`.

    Victor, 2026-10-19: the model is Claude through the Anthropic API with the key as a Unity Catalog secret; the Foundation Model API and AI Gateway are a later switch behind the same seam, so this probe waits for that switch (OA-014 stays open).

## Sources

Fetched 2026-10-19 unless noted.

Anthropic, Claude dashboards and artifacts
- Get started with Claude Dashboards: https://support.claude.com/en/articles/17454700-get-started-with-claude-dashboards ("A dashboard is an artifact made from the Dashboards template. Claude writes a SQL query for each chart and runs it against your data source.")
- What are artifacts and how do I use them: https://support.claude.com/en/articles/17153992 ("Everything you make is saved to the Artifacts tab in your Claude sidebar"; "Storage has a 20 MB limit per artifact and accepts text only")
- Artifacts admin guide for Team and Enterprise: https://support.claude.com/en/articles/16994751 ("Build dashboards from a data warehouse or connected apps, with each chart showing its query and when it was last refreshed."; "Artifacts that use connected apps or ask Claude questions can't use 'Anyone with the link.'")
- Share artifacts: https://support.claude.com/en/articles/9547008 ("Artifacts start private to you. Nothing is shared until you share it.")
- Connecting your apps to Claude: https://support.claude.com/en/articles/11176164 ("Each person still needs to authenticate individually before they can use it.")
- Release notes: https://support.claude.com/en/articles/12138966-release-notes (no dashboards entry; scheduled tasks entries 2025-11-24, 2026-02-25, 2026-07-07)
- Launch article, Dashboards and Motion, 2026-10-08: https://claude.com/resources/articles/dashboards-and-motion ("Dashboards work alongside your BI and analytics tools."; send-to list; bike-share demo)
- TestingCatalog, 2026-10-08: https://www.testingcatalog.com/claude-launches-dashboards-and-motion-in-beta.md (links the launch article; "Claude Dashboards and Claude Motion are in beta today.")
- eesel review (secondary; quotes Anthropic help text): https://www.eesel.ai/blog/claude-dashboards-review ("Viewers use their own access."; "If a viewer can't access a data source, that part of the artifact shows an error instead of your data.")

Anthropic, platform and Agent SDK
- Models overview: https://platform.claude.com/docs/en/about-claude/models/overview ("Every Claude model ID is a pinned snapshot, including the dateless IDs used from the 4.6 generation on.")
- Structured outputs: https://platform.claude.com/docs/en/build-with-claude/structured-outputs ("The `output_format` parameter is deprecated and will be removed in the future.")
- Prompt caching: https://platform.claude.com/docs/en/build-with-claude/prompt-caching ("You can define up to 4 cache breakpoints."; minimum-token table)
- Agent SDK overview: https://code.claude.com/docs/en/agent-sdk/overview ("Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK.")
- Agent SDK TypeScript reference: https://code.claude.com/docs/en/agent-sdk/typescript ("The SDK bundles a native Claude Code binary for your platform as an optional dependency")
- Agent SDK subagents: https://code.claude.com/docs/en/agent-sdk/subagents (AgentDefinition fields; depth, concurrency and spend caps)
- Claude Code environment variables: https://code.claude.com/docs/en/env-vars (`ANTHROPIC_BASE_URL`: "Override the API endpoint to route requests through a proxy or gateway.")
- Other LLM gateways: https://code.claude.com/docs/en/llm-gateway ("Any gateway that exposes a supported API format works.")
- `@anthropic-ai/sdk` CHANGELOG: https://raw.githubusercontent.com/anthropics/anthropic-sdk-typescript/refs/heads/main/CHANGELOG.md (0.135.0 2026-10-15; 0.134.0 2026-10-14 OpenTelemetry)
- The `claude-api` skill bundled with Claude Code (model defaults, 5.5-family breaking behaviours), read 2026-10-19

Databricks
- Query with the Anthropic Messages API: https://docs.databricks.com/aws/en/machine-learning/model-serving/query-anthropic-messages (`/ai-gateway/anthropic`, `system.ai.claude-sonnet-5-5`, "only compatible with Anthropic pay per token foundation models and external models")
- AppKit docs via `npx @databricks/appkit@0.88.1 docs` (index, `./docs/architecture.md`, `./docs/faq.md`, "appkit-ui API reference", `--full` grep for deprecations), 2026-10-19
- `node_modules/@databricks/appkit-ui/package.json` and `dist/react/index.d.ts` (dependencies, exported chart components)

Frontend packages
- `npm view <pkg> version dist-tags time.modified` for every package in the table, 2026-10-19
- React Router CHANGELOG: https://raw.githubusercontent.com/remix-run/react-router/refs/heads/main/packages/react-router/CHANGELOG.md (8.0.0 major changes; 8.4.0 deprecation)
- React Router releases: https://github.com/remix-run/react-router/releases (v8.4.0 dated 15 Sep)

HTML email
- Litmus, rendering differences in Microsoft Outlook clients: https://www.litmus.com/blog/a-guide-to-rendering-differences-in-microsoft-outlook-clients ("These use Word as the rendering engine")
- Can I Email, `@font-face`: https://www.caniemail.com/features/css-at-font-face/ (Gmail "Not supported. Roboto and Google Sans can be used")
- Can I Email, `<style>`: https://www.caniemail.com/features/html-style/ ("The size of the <style> tag is limited to 16 KB.")
- Can I Email, `display:flex`: https://www.caniemail.com/features/css-display-flex/
- Can I Email, `background-image`: https://www.caniemail.com/features/css-background-image/
- Gmail clipping at about 102 KB: vendor guides surfaced by search (e.g. https://suped.com/email-deliverability/answers/how-to-reduce-html-email-file-size-to-avoid-clipping-in-gmail); not confirmed against Google documentation

Cauchy plugin 1.1.1 (on disk)
- `/Users/victorkuznetsov/.claude/plugins/cache/cauchy/cauchy/1.1.1/skills/docs-html-report/SKILL.md`
- `/Users/victorkuznetsov/.claude/plugins/cache/cauchy/cauchy/1.1.1/skills/docs-html-report/reference/RENDER.md`
- `/Users/victorkuznetsov/.claude/plugins/cache/cauchy/cauchy/1.1.1/skills/docs-md-to-html/SKILL.md` and `scripts/md_to_html.py`
- `/Users/victorkuznetsov/.claude/plugins/cache/cauchy/cauchy/1.1.1/brand/README.md`, `brand/assets/template.html`, `brand/assets/icons.svg`

This repository, read on 2026-10-19 (the paths are those files' successors after CAU-2158, whose content has changed since; `server/*` was removed by CAU-2165)
- `CLAUDE.md`, `memory-bank/SYSTEM-PATTERNS.md`, `src/package.json`, `src/package-lock.json`, `src/ui/app.tsx`, `src/apps/<bank>/ui/main.tsx`, `src/ui/pages/ask.tsx`, `src/ui/pages/findings.tsx`, `src/ui/components/charts.tsx`, `src/ui/index.css`, `src/vite.config.ts`, `server/model/anthropic-model.ts`, `server/model/model-service.ts`, `server/model/index.ts`, `server/agents/report.ts`
