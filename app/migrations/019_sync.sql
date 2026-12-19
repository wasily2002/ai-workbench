CREATE TABLE IF NOT EXISTS nodes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, endpoint TEXT, role TEXT, token TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS sync_queue (
  id INTEGER PRIMARY KEY AUTOINCREMENT, table_name TEXT, pk INTEGER, payload TEXT);
CREATE TABLE IF NOT EXISTS sync_cursors (
  node_id INTEGER PRIMARY KEY, last_pulled_at TEXT);
