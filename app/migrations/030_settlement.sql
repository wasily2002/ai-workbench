ALTER TABLE revenue_splits ADD COLUMN settlement_provider TEXT;
ALTER TABLE revenue_splits ADD COLUMN settlement_batch_id TEXT;
ALTER TABLE revenue_splits ADD COLUMN settlement_tx_id TEXT;
ALTER TABLE revenue_splits ADD COLUMN settlement_status TEXT DEFAULT 'pending';
ALTER TABLE revenue_splits ADD COLUMN settled_at TEXT;
CREATE TABLE IF NOT EXISTS settlement_batches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, order_id INTEGER NOT NULL,
  batch_id TEXT, status TEXT DEFAULT 'submitted', request_json TEXT, response_json TEXT,
  created_at TEXT DEFAULT (datetime('now')), updated_at TEXT);
CREATE TABLE IF NOT EXISTS settlement_reconciliations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL, batch_id TEXT,
  internal_total REAL, provider_total REAL, diff REAL, status TEXT DEFAULT 'matched',
  detail_json TEXT, created_at TEXT DEFAULT (datetime('now')));
