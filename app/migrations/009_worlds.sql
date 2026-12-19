CREATE TABLE IF NOT EXISTS worlds (
  world_id TEXT PRIMARY KEY, name TEXT, manifest_json TEXT, public_key TEXT,
  manifest_hash TEXT, signature TEXT, entry TEXT, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS world_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, world_id TEXT, token TEXT UNIQUE, visitor TEXT,
  expires_at TEXT, closed_at TEXT, bill_json TEXT, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS universe_worlds (
  world_id TEXT PRIMARY KEY, name TEXT, manifest_hash TEXT, endpoint TEXT,
  signature TEXT, last_seen TEXT);
