CREATE TABLE jobs (
  id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, filename TEXT, size INTEGER, pages INTEGER,
  kind TEXT NOT NULL DEFAULT 'pdf',      -- pdf | url
  status TEXT NOT NULL,                  -- queued | running | done | failed | purged
  created REAL, dispatched REAL, started REAL, finished REAL,
  stage TEXT, pct INTEGER DEFAULT 0,
  provider TEXT, model TEXT, craft TEXT,
  cost REAL, prompt_tokens INTEGER, completion_tokens INTEGER,
  n_err INTEGER DEFAULT 0, n_warn INTEGER DEFAULT 0,
  edited INTEGER DEFAULT 0, error TEXT
);
CREATE INDEX jobs_sha ON jobs(sha256);
CREATE INDEX jobs_created ON jobs(created);
CREATE INDEX jobs_status ON jobs(status);
CREATE TABLE login_fails (ip TEXT NOT NULL, t REAL NOT NULL);
CREATE INDEX login_fails_ip ON login_fails(ip);
