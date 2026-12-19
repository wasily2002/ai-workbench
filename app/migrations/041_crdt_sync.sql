ALTER TABLE sync_queue ADD COLUMN crdt_type TEXT;
ALTER TABLE sync_queue ADD COLUMN crdt_payload TEXT;
CREATE TABLE IF NOT EXISTS crdt_orset_state (
  id INTEGER PRIMARY KEY AUTOINCREMENT, collection TEXT NOT NULL, item TEXT NOT NULL,
  adds TEXT DEFAULT '[]', removes TEXT DEFAULT '[]',
  updated_at TEXT DEFAULT (datetime('now')), UNIQUE(collection, item));
