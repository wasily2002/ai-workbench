CREATE TABLE IF NOT EXISTS personal_data_retention (
  id INTEGER PRIMARY KEY AUTOINCREMENT, data_type TEXT NOT NULL, ref_table TEXT NOT NULL,
  ref_id INTEGER NOT NULL, retention_days INTEGER NOT NULL, expires_at TEXT NOT NULL,
  created_at TEXT DEFAULT (datetime('now')));
CREATE INDEX IF NOT EXISTS idx_pdr_expires ON personal_data_retention(expires_at);
CREATE TABLE IF NOT EXISTS privacy_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT, ref_table TEXT, ref_id INTEGER, detail TEXT,
  created_at TEXT DEFAULT (datetime('now')));
