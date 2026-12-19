CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, file_id INTEGER NOT NULL, version_id INTEGER,
  chunk_index INTEGER, chunk_text TEXT, heading_path TEXT, page_no INTEGER,
  start_offset INTEGER, end_offset INTEGER, chunk_strategy_version TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  chunk_id UNINDEXED, chunk_text, heading_path, tokenize='unicode61');
CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
  file_id UNINDEXED, title, original_path, tokenize='unicode61');
CREATE TABLE IF NOT EXISTS embeddings (
  id INTEGER PRIMARY KEY AUTOINCREMENT, chunk_id INTEGER NOT NULL, vector BLOB, model TEXT,
  created_at TEXT DEFAULT (datetime('now')));
