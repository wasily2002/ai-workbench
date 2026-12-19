ALTER TABLE sync_queue ADD COLUMN lamport_clock INTEGER DEFAULT 0;
ALTER TABLE sync_queue ADD COLUMN origin_node TEXT;
ALTER TABLE sync_queue ADD COLUMN updated_at TEXT;
CREATE TABLE IF NOT EXISTS sync_conflicts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id INTEGER,
  local_value TEXT, remote_value TEXT, winner TEXT, created_at TEXT DEFAULT (datetime('now')));
