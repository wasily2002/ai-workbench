CREATE TABLE IF NOT EXISTS compliance_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, payment_id INTEGER, hash TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS compliance_packs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, status TEXT, zip_path TEXT,
  manifest_hash TEXT, created_at TEXT DEFAULT (datetime('now')));
