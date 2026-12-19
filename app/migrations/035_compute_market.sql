CREATE TABLE IF NOT EXISTS compute_providers (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, capability TEXT, endpoint TEXT,
  price_per_unit REAL, status TEXT DEFAULT 'online', public_key TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS compute_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER, provider_id INTEGER,
  status TEXT DEFAULT 'queued', bid REAL, created_at TEXT DEFAULT (datetime('now')), finished_at TEXT);
