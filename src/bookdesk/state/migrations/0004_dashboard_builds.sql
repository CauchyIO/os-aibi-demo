-- Background dashboard builds (CAU-2184): a build runs longer than the Apps proxy lets one request
-- live (120 s), so the page starts it, then polls its row and its status lines. Both are kept here, in
-- the app's state (Lakebase on acc), so any instance answers the poll and a reload picks the build back
-- up; the events are what the page shows and what the trace holds. No credential or prompt is stored.
-- `status`: running, succeeded, clarifying, failed or cancelled. Times as in 0002.
CREATE TABLE IF NOT EXISTS dashboard_builds (
  build_id TEXT PRIMARY KEY,
  profile TEXT NOT NULL,
  owner_email TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  dashboard_id TEXT,
  status TEXT NOT NULL,
  agent TEXT,
  round_no INTEGER NOT NULL,
  cost_json TEXT NOT NULL,
  error TEXT,
  started_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS dashboard_builds_conversation ON dashboard_builds (profile, owner_email, conversation_id);
CREATE TABLE IF NOT EXISTS dashboard_build_events (
  build_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  agent TEXT NOT NULL,
  round_no INTEGER NOT NULL,
  kind TEXT NOT NULL,
  line TEXT NOT NULL,
  PRIMARY KEY (build_id, seq)
);
