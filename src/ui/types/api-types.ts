/** Wire types shared by server and client. Kept small on purpose; SQL results are plain rows. */

export type Row = Record<string, unknown>;

export interface QueryResponse {
  queryKey: string;
  rows: Row[];
  rowCount: number;
  /** Where the rows came from: the local DuckDB file or a Databricks SQL warehouse. */
  source: "duckdb" | "databricks";
  elapsedMs: number;
}

export interface ApiError {
  error: string;
  detail?: string;
}

export type Severity = "info" | "watch" | "act";

export interface FindingEvidence {
  label: string;
  value: string;
}

/** The agent's own word that a thread's condition no longer holds (CAU-2195). */
export interface FindingResolution {
  /** The first run that found the condition cleared. */
  sinceMonth: string;
  /** The latest run that still found it cleared; the figures are that run's. */
  asOfMonth: string;
  /** The figure that cleared it. */
  figure: FindingEvidence;
  /** The rule's other figures the sentence quotes. */
  evidence: FindingEvidence[];
  sentence: string;
  resolvedAt: string;
}

/** One output of one agent run: what happened, why, what to do, and the SQL that proves it. */
export interface Finding {
  findingId: string;
  profile: string;
  agentKey: string;
  agentName: string;
  severity: Severity;
  title: string;
  /** The explanation, in plain language, with the numbers in it. */
  explanation: string;
  /** The proposed change, one paragraph. */
  proposal: string;
  evidence: FindingEvidence[];
  /** Rows the reader can inspect; small on purpose. */
  rows: Row[];
  /** The query keys the agent ran, so every number is reproducible. */
  queryKeys: string[];
  detectedAt: string;
  /** The month the finding refers to, when it is month-bound. */
  asOfMonth: string | null;
  status: "new" | "acknowledged" | "dismissed";
  reportPath: string | null;
  /** Who wrote the explanation and proposal: "rules", or the model that rewrote them from the agent's figures. */
  authoredBy: string;
  /** What the finding is about within its agent (a product, a cohort); runs on the same subject thread together. */
  threadKey: string;
  /** Set on a thread's latest finding when a later run of its agent saw the condition cleared. */
  resolution: FindingResolution | null;
}

export interface AgentInfo {
  key: string;
  name: string;
  purpose: string;
  /** Cron expression the scheduler uses locally; a Lakeflow job schedule on Databricks. */
  schedule: string;
  profiles: string[];
  queryKeys: string[];
}

export interface AgentRunResult {
  agentKey: string;
  profile: string;
  startedAt: string;
  elapsedMs: number;
  findings: Finding[];
  error?: string;
  /** The threads this run resolved: each thread's latest finding with its resolution. */
  resolved: Finding[];
}

export interface GenieAnswer {
  question: string;
  /** The SQL that produced the answer; always shown to the reader. */
  sql: string;
  summary: string;
  rows: Row[];
  /** How the answer was produced: the curated matcher, a model writing SQL, or the Genie space on Databricks. */
  provider: "curated-local" | "model" | "genie";
  /** The model that wrote the SQL and the summary, when provider is "model". */
  model: string | null;
  matchedQuestion: string | null;
  /** The model's one-line reading of the question, with any assumption it made. */
  note: string | null;
  suggestions: string[];
}

/** One panel of the page a question was asked from: its message title, subject line and saved query (CAU-2215). */
export interface PagePanel {
  message: string;
  subject?: string;
  source: string;
}

/**
 * The page a question was asked from (CAU-2215): text for Ask's prompts, never SQL, never evidence for the number guard.
 * The server refuses a context over `PAGE_CONTEXT_CAPS` with 400 (`PageContext` in `api_types.py`); the client clips to them.
 */
export interface PageContext {
  path: string;
  title: string;
  question?: string;
  asOf?: string;
  panels: PagePanel[];
}

/** The caps, in characters (and panels), that `api_types.py` enforces. */
export const PAGE_CONTEXT_CAPS = { path: 120, title: 80, question: 300, message: 300, subject: 400, source: 64, panels: 16 } as const;

/** `POST /api/genie/ask` body. */
export interface AskRequest {
  question: string;
  context?: PageContext;
}

/** Whether every figure in an answer's summary is in its rows, and the figures that are not (CAU-2218). */
export interface NumberGuard {
  passed: boolean;
  invented: string[];
  /** Figures the summary quotes from the page it was asked on, not from its rows (CAU-2219); they do not fail it. */
  fromPage: string[];
}

/** Which catalogs an answer's SQL reads; "outside" is shown as "outside this bank's data" (CAU-2218). */
export interface CatalogCheck {
  status: "inside" | "outside" | "unknown";
  bankCatalog: string;
  catalogs: string[];
  outside: string[];
  /** Tables named without a catalog where none is implied; the status is "unknown" when any is left. */
  unresolved: string[];
}

/** One answerer's answer to a compared question: what each column of the two-answer view shows. */
export interface ComparedSide {
  answerer: "book_desk" | "genie_one";
  /**
   * "running": Genie One is still thinking (poll `GET /api/genie/answers/{id}`); "login_required": it asked the user to
   * sign in again; "unavailable": no user token to ask with.
   */
  status: "running" | "answered" | "failed" | "timeout" | "login_required" | "unavailable";
  /** Why there is no answer, or what to know about it; null when there is nothing to say. */
  reason: string | null;
  summary: string;
  sql: string;
  rows: Row[];
  /** The time it took; while running, the time so far. */
  seconds: number;
  /** Null only while running. */
  numberGuard: NumberGuard | null;
  catalogCheck: CatalogCheck | null;
  /** Genie One's link back into the workspace, when it gave one. */
  deepLink: string | null;
  /** The time is the one measured when this answer was recorded live (the laptop's replay, CAU-2219). */
  recorded: boolean;
  /** The answer rests on a query whose SQL Genie did not return, so its catalog is not checked (CAU-2219). */
  answerSqlMissing: boolean;
}

export interface Comparison {
  /** The parent trace both answers are spans of: the key of `POST /api/genie/vote`; null when tracing is off. */
  traceId: string | null;
  /** How the question went to Genie One: with the bank's preamble, or as the user wrote it. */
  genieMode: "preamble" | "plain";
  bookDesk: ComparedSide;
  /** Genie One's side as the first response leaves it: running, or already ended without an answer. */
  genie: ComparedSide;
  /** The key of `GET /api/genie/answers/{id}`, which gives Genie One's side until it ends. */
  genieAnswerId: string;
}

/** `GET /api/genie/answers/{id}`: Genie One's side of a comparison, running until it ends. */
export interface GenieAnswerState extends ComparedSide {
  genieAnswerId: string;
  traceId: string | null;
}

/** `POST /api/genie/ask` with the bank's comparison on: today's answer, unchanged, plus both sides. */
export interface ComparedAnswer extends GenieAnswer {
  comparison: Comparison;
}

/**
 * The steps of one Ask while it runs (CAU-2224), in their order: reading the question, the SQL written and guarded, the
 * query running, its rows, the summary being written and checked, then the answer (or the error that ended it). A
 * query that failed or was refused is written again: `reading` again (with the reason), then `sql` and `running`.
 */
export type AskStep = "reading" | "sql" | "running" | "rows" | "summarising" | "answer" | "error";

/** One step of a running Ask; null where it carries nothing. Only `answer` carries a summary, after its guard. */
export interface AskStepEvent {
  step: AskStep;
  /** Seconds since the Ask started. */
  seconds: number;
  /** `sql`: the guarded SQL and the model's reading of the question. */
  sql: string | null;
  note: string | null;
  /** `rows`: what the query returned, and how many. */
  rows: Row[] | null;
  rowCount: number | null;
  /** `answer`: what `POST /api/genie/ask` returns for the same question. */
  answer: GenieAnswer | ComparedAnswer | null;
  /** `error`: why the Ask ended without an answer, in words for the user; on a later `reading`, why the query failed. */
  error: string | null;
}

/** `POST /api/genie/asks` (202) and `GET /api/genie/asks/{id}`: the steps so far of the panel's Ask (CAU-2224). */
export interface AskRunState {
  askId: string;
  status: "running" | "answered" | "failed";
  steps: AskStepEvent[];
}

export type VoteChoice = "Book Desk" | "Genie" | "Same";

/** `POST /api/genie/vote` body. */
export interface VoteRequest {
  traceId: string;
  choice: VoteChoice;
}

export interface VoteRecorded {
  traceId: string;
  choice: VoteChoice;
}

/** GET /api/health: what this server is and which bank it is pinned to. */
export interface Health {
  ok: boolean;
  queries: number;
  source: "duckdb" | "databricks";
  /** The bank the server is pinned to; null locally, where the header chooses. */
  profile: string | null;
  model: { provider: "anthropic" | "databricks" | "none"; model: string };
  /** The identity the app sees on this request: the forwarded user, and whether their queries run on their behalf. */
  identity: { email: string | null; user: string | null; onBehalfOf: boolean };
  /** The laptop replays recorded Ask answers for their questions (`ASK_REPLAY`, CAU-2215); false on Databricks. */
  askReplay: boolean;
}

export interface WhoAmI {
  user: string;
  email: string;
  /** Who the queries run as. Locally the developer; on Databricks the app service principal or OBO. */
  executionIdentity: string;
  source: "local" | "databricks";
}
