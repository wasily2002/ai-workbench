CREATE TABLE IF NOT EXISTS captures (
  id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT, title TEXT, client_capture_id TEXT,
  content_md TEXT, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS capture_keys (
  client_capture_id TEXT PRIMARY KEY, capture_id INTEGER, created_at TEXT DEFAULT (datetime('now')));
