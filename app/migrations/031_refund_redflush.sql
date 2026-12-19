ALTER TABLE invoices ADD COLUMN red_flush_no TEXT;
ALTER TABLE invoices ADD COLUMN red_flushed_at TEXT;
ALTER TABLE invoices ADD COLUMN red_flush_reason TEXT;
ALTER TABLE invoices ADD COLUMN status TEXT DEFAULT 'issued';
CREATE TABLE IF NOT EXISTS refund_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, payment_id INTEGER NOT NULL, order_id INTEGER NOT NULL,
  reason TEXT, amount REAL, license_revoked INTEGER DEFAULT 0, invoice_red_flushed INTEGER DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now')));
ALTER TABLE orders ADD COLUMN refunded_at TEXT;
ALTER TABLE effect_licenses ADD COLUMN revoked_at TEXT;
ALTER TABLE dataset_licenses ADD COLUMN revoked_at TEXT;
