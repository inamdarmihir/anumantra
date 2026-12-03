CREATE TABLE IF NOT EXISTS issues (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  area TEXT NOT NULL,
  photo_key TEXT,
  reporter_name TEXT NOT NULL,
  show_name INTEGER NOT NULL DEFAULT 0,
  manage_token_hash TEXT NOT NULL,
  category TEXT NOT NULL,
  severity INTEGER NOT NULL,
  confidence REAL NOT NULL,
  summary TEXT NOT NULL,
  ward_office TEXT,
  chain_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'new',
  stage INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS petitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL REFERENCES issues(id),
  stage INTEGER NOT NULL,
  to_json TEXT NOT NULL,
  cc_json TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'draft',
  sent_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL REFERENCES issues(id),
  at TEXT NOT NULL,
  kind TEXT NOT NULL,
  note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_petitions_issue ON petitions(issue_id, state);
CREATE INDEX IF NOT EXISTS idx_events_issue ON events(issue_id);
