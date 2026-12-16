-- Personal dashboards (CAU-2161; docs/research/dashboards-design.md § Tables). Every row carries the
-- bank (`profile`: one database per bank on acc, every bank in the dev file) and `owner_email`, the
-- dashboard owner's address as X-Forwarded-Email gave it (locally DEVELOPER_EMAIL), lower case.
-- Times are ISO 8601 UTC strings with milliseconds, as the findings' `detected_at`.
CREATE TABLE IF NOT EXISTS dashboards (
  dashboard_id TEXT PRIMARY KEY,
  profile TEXT NOT NULL,
  owner_email TEXT NOT NULL,
  title TEXT NOT NULL,
  question TEXT NOT NULL,
  current_version INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  archived_at TEXT
);
CREATE INDEX IF NOT EXISTS dashboards_owner ON dashboards (profile, owner_email);
-- Immutable: a changed specification is a new version; restoring an old one saves it again.
CREATE TABLE IF NOT EXISTS dashboard_versions (
  dashboard_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  profile TEXT NOT NULL,
  owner_email TEXT NOT NULL,
  spec_json TEXT NOT NULL,
  spec_hash TEXT NOT NULL,
  written_by TEXT NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL,
  PRIMARY KEY (dashboard_id, version)
);
-- No row: private. `grantee` is a lower-case address in this app, or '*' for everyone in this app.
CREATE TABLE IF NOT EXISTS dashboard_shares (
  dashboard_id TEXT NOT NULL,
  grantee TEXT NOT NULL,
  profile TEXT NOT NULL,
  owner_email TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (dashboard_id, grantee)
);
CREATE INDEX IF NOT EXISTS dashboard_shares_grantee ON dashboard_shares (profile, grantee);
-- One schedule per dashboard ("Schedule the interpretation", CAU-2163); "Stop" sets active false.
CREATE TABLE IF NOT EXISTS dashboard_schedules (
  dashboard_id TEXT PRIMARY KEY,
  profile TEXT NOT NULL,
  owner_email TEXT NOT NULL,
  frequency TEXT NOT NULL,
  weekday INTEGER,
  day_of_month INTEGER,
  time_of_day TEXT NOT NULL,
  timezone TEXT NOT NULL,
  recipients_json TEXT NOT NULL,
  active BOOLEAN NOT NULL,
  next_run_at TEXT,
  last_run_at TEXT,
  last_run_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
-- One row per refresh (a build, "Refresh now", a scheduled run), with every tile's result, so a later
-- story can compare runs (CAU-2175) without a migration; the last KEEP_RUNS per dashboard are kept.
CREATE TABLE IF NOT EXISTS dashboard_runs (
  run_id TEXT PRIMARY KEY,
  dashboard_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  profile TEXT NOT NULL,
  owner_email TEXT NOT NULL,
  kind TEXT NOT NULL,
  triggered_by TEXT NOT NULL,
  as_of TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  results_json TEXT,
  error TEXT,
  latency_ms INTEGER,
  interpretation TEXT,
  interpretation_authored_by TEXT,
  model TEXT,
  input_tokens INTEGER,
  output_tokens INTEGER,
  recipients_json TEXT,
  sent_at TEXT
);
CREATE INDEX IF NOT EXISTS dashboard_runs_dashboard ON dashboard_runs (dashboard_id, started_at);
-- The conversation that builds or edits a dashboard (CAU-2162, CAU-2163), private to its owner.
CREATE TABLE IF NOT EXISTS chat_messages (
  message_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  profile TEXT NOT NULL,
  owner_email TEXT NOT NULL,
  dashboard_id TEXT,
  role TEXT NOT NULL,
  content_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (conversation_id, seq)
);
