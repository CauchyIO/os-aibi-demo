/**
 * The wire of /api/dashboards (CAU-2163); `src/bookdesk/dashboards/wire.py` holds the pydantic twins.
 * A view is built for one reader: the owner's carries addresses (recipients, who it is shared with),
 * a viewer's carries none, only the owner's name.
 */

import type { GenieAnswer, Row } from "./api-types";

export type DashboardRole = "owner" | "viewer";
export type ChartKind = "kpi" | "month_line" | "month_bars" | "month_area" | "category_bars" | "table";
export type TileUnit = "money" | "count" | "share" | "points" | "per_1000" | "bps" | "number" | "text" | "month";
export type Frequency = "daily" | "weekly" | "monthly";

export interface TileView {
  tileId: string;
  title: string;
  chart: ChartKind;
  queryKey: string | null;
  /** The saved query's own title (its first comment line), when it has one. */
  queryTitle: string | null;
  /** The saved query's text or the tile's own SELECT, shown behind a disclosure. */
  sql: string;
  parameters: Record<string, unknown>;
  x: string | null;
  y: string[];
  series: string | null;
  value: string | null;
  columns: string[];
  unit: TileUnit;
  digits: number | null;
  columnUnits: Record<string, TileUnit>;
  maxRows: number;
  /** The number guard's note when it rewrote the tile's title. */
  guardNote: string | null;
  writtenBy: string;
  builtAsOf: string | null;
}

export interface TileResult {
  tileId: string;
  ok: boolean;
  rows: Row[];
  rowCount: number;
  truncated: boolean;
  error: string | null;
  errorClass: string | null;
  parameters: Record<string, unknown>;
  ranAt: string | null;
}

export interface RunView {
  runId: string;
  kind: string;
  /** The data month every tile read. */
  asOf: string;
  startedAt: string;
  finishedAt: string | null;
  status: "running" | "succeeded" | "partial" | "failed";
  error: string | null;
  results: TileResult[];
  interpretation: string | null;
  interpretationAuthoredBy: string | null;
}

export interface ScheduleView {
  frequency: Frequency;
  weekday: number | null;
  dayOfMonth: number | null;
  timeOfDay: string;
  timezone: string;
  /** The owner's view only. */
  recipients: string[] | null;
  active: boolean;
  nextRunAt: string | null;
  lastRunAt: string | null;
  lastRunId: string | null;
}

export interface BuiltBy {
  writtenBy: string;
  author: string;
  model: string | null;
  builtAt: string;
  questionReading: string | null;
}

export interface SpecView {
  title: string;
  question: string;
  tiles: TileView[];
  layout: string[][];
  builtBy: BuiltBy;
}

export interface DashboardView {
  dashboardId: string;
  title: string;
  question: string;
  role: DashboardRole;
  ownerName: string;
  currentVersion: number;
  createdAt: string;
  updatedAt: string;
  spec: SpecView;
  lastRun: RunView | null;
  schedule: ScheduleView | null;
  /** The owner's view only: the addresses it is shared with. */
  sharedWith: string[] | null;
  sharedWithEveryone: boolean | null;
}

export interface DashboardListItem {
  dashboardId: string;
  title: string;
  question: string;
  role: DashboardRole;
  ownerName: string;
  currentVersion: number;
  updatedAt: string;
  lastRunAt: string | null;
  scheduleActive: boolean;
  nextRunAt: string | null;
  /** Names, on the owner's own rows. */
  sharedWith: string[];
  sharedWithEveryone: boolean;
}

export interface VersionView {
  version: number;
  writtenBy: string;
  note: string | null;
  createdAt: string;
  title: string;
  tiles: number;
  current: boolean;
}

export interface BuildCostView {
  toolCalls: number;
  inputTokens: number;
  outputTokens: number;
  seconds: number;
  budgetToolCalls: number;
  budgetInputTokens: number;
  budgetOutputTokens: number;
}

/** What one agent of the team spent over every round it ran in (CAU-2184). */
export interface AgentCostView {
  agent: string;
  /** "SQL engineer", as the page names it. */
  title: string;
  runs: number;
  toolCalls: number;
  inputTokens: number;
  outputTokens: number;
  seconds: number;
}

export interface FindingView {
  owner: string;
  ownerTitle: string;
  severity: "blocking" | "advisory";
  text: string;
  tileId: string | null;
  source: "code" | "model";
}

/** The reviewer's last verdict on the proposal, with the advice left open. */
export interface ReviewView {
  verdict: "passed" | "passed_with_advice";
  stoppedBy: "pass" | "budget" | "no_progress";
  summary: string;
  openFindings: FindingView[];
  sendBacks: number;
}

export interface Proposal {
  spec: SpecView;
  note: string;
  cost: BuildCostView;
  asOf: string;
  results: TileResult[];
  /** The team's review; null for the prepared builder. */
  review: ReviewView | null;
  rounds: number;
  agents: AgentCostView[];
  /** The background build that wrote it, whose status lines stay readable. */
  buildId: string | null;
}

export interface ClarifyingQuestionView {
  question: string;
  default: string;
}

/** The team's questions instead of a dashboard: answer them, or build with their defaults. */
export interface ClarificationView {
  note: string;
  questions: ClarifyingQuestionView[];
  buildId: string | null;
}

export type BuildStatus = "running" | "succeeded" | "clarifying" | "failed" | "cancelled";

export interface BuildEventView {
  seq: number;
  at: string;
  agent: string;
  agentTitle: string;
  round: number;
  kind: "start" | "step" | "done" | "send_back" | "review" | "warning";
  text: string;
}

/** A background build as the page polls it (`GET /api/dashboards/builds/{id}`). */
export interface BuildView {
  buildId: string;
  conversationId: string;
  dashboardId: string | null;
  status: BuildStatus;
  agent: string | null;
  agentTitle: string | null;
  round: number;
  events: BuildEventView[];
  cost: BuildCostView;
  /** Elapsed since it started, or until it ended. */
  seconds: number;
  budgetSeconds: number;
  startedAt: string;
  finishedAt: string | null;
  error: string | null;
}

/** `POST /api/dashboards/builds` answers at once with the build to poll. */
export interface BuildStarted {
  buildId: string;
  conversationId: string;
  status: BuildStatus;
}

/** A small question answered in the chat by Ask instead of a dashboard (CAU-2210), with why the team chose it. */
export interface ChatAnswerView {
  answer: GenieAnswer;
  /** The interpreter's one line: why a chat answer rather than a dashboard. */
  reason: string;
  /** How long the answer took, from the question to the rows. */
  seconds: number;
  /** A query ran and gave nothing to show: it failed, or the model's corrected query could not be read. */
  failed: boolean;
  buildId: string | null;
}

export interface ConversationMessage {
  seq: number;
  role: "user" | "assistant";
  text: string;
  createdAt: string;
}

export interface ConversationView {
  conversationId: string;
  dashboardId: string | null;
  messages: ConversationMessage[];
  /** The last proposal, still keepable after a change the builder refused. */
  proposal: Proposal | null;
  /** Set when the builder's last answer was a refusal. */
  refusal: BuildRefusal | null;
  /** Set when the builder's last answer was questions, still unanswered. */
  clarification: ClarificationView | null;
  /** Set when the builder's last word was a chat answer (CAU-2210). */
  answer: ChatAnswerView | null;
  /** A build of this conversation still running: a reload picks it up. */
  activeBuildId: string | null;
  /** The conversation's latest build, whose status lines stay readable after it ended. */
  lastBuildId: string | null;
}

/** The builder's last answer when it built nothing: why, and the questions it can build. */
export interface BuildRefusal {
  error: string;
  suggestions: string[];
}

export interface BuilderSetup {
  /** "prepared": the bank's prepared dashboards, no model; "agent": the team of four agents; "replay": recorded team builds on a laptop. */
  builder: "prepared" | "agent" | "replay";
  modelConfigured: boolean;
  model: string | null;
  suggestions: string[];
  /** The zone the bank's scheduled jobs run in, the schedule form's default. */
  defaultTimezone: string;
  timezones: string[];
  /** The address the reader's rows carry; null when nothing may be written. */
  me: string | null;
}

export interface ScheduleInput {
  frequency: Frequency;
  weekday: number | null;
  dayOfMonth: number | null;
  timeOfDay: string;
  timezone: string;
  recipients: string[];
}
