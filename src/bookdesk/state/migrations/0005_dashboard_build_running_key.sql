-- One running build per conversation (CAU-2203, OA-154): the key `profile|owner|conversation` while a build
-- runs, NULL once it ends, under a unique index, so two simultaneous starts in one conversation cannot both
-- insert: the second's insert does nothing and the page reads the first. Both engines allow many NULLs under a
-- unique index.
ALTER TABLE dashboard_builds ADD COLUMN IF NOT EXISTS running_key TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS dashboard_builds_running ON dashboard_builds (running_key);
