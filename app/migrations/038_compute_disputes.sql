CREATE TABLE IF NOT EXISTS compute_disputes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL,
  provider_bill REAL, platform_bill REAL, diff REAL, reason TEXT,
  status TEXT DEFAULT 'open', resolver_id INTEGER, resolution TEXT,
  created_at TEXT DEFAULT (datetime('now')), resolved_at TEXT);
