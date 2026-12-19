CREATE TABLE IF NOT EXISTS platform_rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, version TEXT, body TEXT,
  status TEXT DEFAULT 'draft', effective_at TEXT, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS rule_acceptances (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, rule_version TEXT,
  user_id INTEGER, accepted_at TEXT DEFAULT (datetime('now')));
