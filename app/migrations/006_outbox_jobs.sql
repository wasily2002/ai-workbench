CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, payload_json TEXT,
  status TEXT DEFAULT 'pending', priority INTEGER DEFAULT 0, retry_count INTEGER DEFAULT 0,
  last_error TEXT, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, status TEXT DEFAULT 'pending',
  payload_json TEXT, result_json TEXT, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT);
