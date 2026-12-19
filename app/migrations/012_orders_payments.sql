CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_type TEXT, ref_id TEXT, ref_version TEXT,
  buyer TEXT, seller TEXT, amount REAL, currency TEXT DEFAULT 'CNY', status TEXT,
  contract_hash TEXT, rule_version TEXT, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, provider TEXT, status TEXT,
  amount REAL, created_at TEXT DEFAULT (datetime('now')));
