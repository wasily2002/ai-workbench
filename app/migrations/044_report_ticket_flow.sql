ALTER TABLE reports ADD COLUMN resolution TEXT;
ALTER TABLE reports ADD COLUMN resolved_by INTEGER;
ALTER TABLE reports ADD COLUMN resolved_at TEXT;
ALTER TABLE reports ADD COLUMN action TEXT;
ALTER TABLE tickets ADD COLUMN priority TEXT DEFAULT 'normal';
ALTER TABLE tickets ADD COLUMN last_reply_at TEXT;
ALTER TABLE tickets ADD COLUMN closed_at TEXT;
CREATE TABLE IF NOT EXISTS ticket_replies (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL, author_id INTEGER,
  body TEXT, is_internal INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')));
