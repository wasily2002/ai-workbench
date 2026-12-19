CREATE TABLE IF NOT EXISTS effect_packages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, effect_id TEXT, version TEXT, name TEXT,
  sandbox TEXT, entry TEXT, pricing TEXT, license TEXT, permissions TEXT,
  content_hash TEXT, signature TEXT, license_template_hash TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS effect_licenses (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, effect_id TEXT, version TEXT,
  holder TEXT, issuer TEXT, status TEXT, scope TEXT, expires_at TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS effect_orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT, effect_id TEXT, version TEXT, buyer TEXT,
  amount REAL, status TEXT, created_at TEXT DEFAULT (datetime('now')));
