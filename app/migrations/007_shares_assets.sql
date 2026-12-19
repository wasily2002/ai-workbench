CREATE TABLE IF NOT EXISTS shares (
  id INTEGER PRIMARY KEY AUTOINCREMENT, file_id INTEGER, token TEXT UNIQUE,
  expires_at TEXT, published_url TEXT, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS assets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, ref_id INTEGER, owner TEXT,
  created_at TEXT DEFAULT (datetime('now')));
