CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS blobs (
  sha256 TEXT PRIMARY KEY, ref_count INTEGER DEFAULT 0, size INTEGER, mime TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, mime TEXT, source_type TEXT,
  original_path TEXT, current_version_id INTEGER, deleted_at TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS file_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, file_id INTEGER NOT NULL, blob_sha256 TEXT,
  parent_version_id INTEGER, size INTEGER, created_at TEXT DEFAULT (datetime('now')));
