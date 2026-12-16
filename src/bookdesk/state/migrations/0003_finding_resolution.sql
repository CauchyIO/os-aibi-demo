-- A thread's resolution (CAU-2195): set on the thread's latest finding when a later run of its agent
-- saw the condition cleared, as JSON {sinceMonth, asOfMonth, figure, evidence, sentence, resolvedAt};
-- NULL while the thread is open and on every row written before this column existed.
ALTER TABLE findings ADD COLUMN IF NOT EXISTS resolution_json TEXT;
