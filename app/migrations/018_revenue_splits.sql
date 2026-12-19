CREATE TABLE IF NOT EXISTS revenue_splits (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, account TEXT, amount REAL, role TEXT,
  created_at TEXT DEFAULT (datetime('now')));
