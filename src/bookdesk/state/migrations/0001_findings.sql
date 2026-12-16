-- The agents' findings, as the DuckDB store created them before the seam (CAU-2165): a dev file
-- written then is adopted as it is, since every statement is idempotent. Bank-wide, written by the
-- agents as the app's principal, so no owner column; `status` is the latest decision (OA-028).
CREATE TABLE IF NOT EXISTS findings (
  finding_id TEXT PRIMARY KEY,
  profile TEXT NOT NULL,
  agent_key TEXT NOT NULL,
  agent_name TEXT NOT NULL,
  severity TEXT NOT NULL,
  title TEXT NOT NULL,
  explanation TEXT NOT NULL,
  proposal TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  rows_json TEXT NOT NULL,
  query_keys_json TEXT NOT NULL,
  detected_at TEXT NOT NULL,
  as_of_month TEXT,
  status TEXT NOT NULL,
  report_path TEXT,
  authored_by TEXT,
  thread_key TEXT
);
-- stores created before these columns existed; rows from then read as "rules" and thread by agent
ALTER TABLE findings ADD COLUMN IF NOT EXISTS authored_by TEXT;
ALTER TABLE findings ADD COLUMN IF NOT EXISTS thread_key TEXT;
CREATE INDEX IF NOT EXISTS findings_profile_detected ON findings (profile, detected_at);
