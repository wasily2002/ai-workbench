CREATE TABLE IF NOT EXISTS twofa_backup_codes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  code_hash TEXT NOT NULL,
  used_at TEXT,
  created_at TEXT DEFAULT (datetime('now')));

CREATE INDEX IF NOT EXISTS idx_twofa_backup_user ON twofa_backup_codes(user_id, used_at);
