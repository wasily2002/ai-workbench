CREATE TABLE IF NOT EXISTS datasets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, content_root TEXT, owner TEXT,
  compute_only INTEGER DEFAULT 0, important_data INTEGER DEFAULT 0,
  personal_info_included INTEGER DEFAULT 0, pia_completed INTEGER DEFAULT 0,
  registration_authority TEXT, registration_id TEXT, cert_hash TEXT,
  registration_status TEXT DEFAULT 'unregistered',
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS dataset_files (dataset_id INTEGER, file_id INTEGER, PRIMARY KEY (dataset_id, file_id));
CREATE TABLE IF NOT EXISTS dataset_licenses (
  id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER, dataset_id INTEGER,
  holder TEXT, issuer TEXT, status TEXT, scope TEXT, expires_at TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS dataset_access_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id INTEGER, actor TEXT, action TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS dataset_orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id INTEGER, buyer TEXT, amount REAL, status TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS dataset_ledgers (
  dataset_id INTEGER PRIMARY KEY, source_type TEXT, legal_basis TEXT, ip_owner TEXT,
  collected_at TEXT, personal_info_included INTEGER, important_data INTEGER,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS compute_jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id INTEGER, job_type TEXT, status TEXT,
  result_json TEXT, billing_json TEXT, created_at TEXT DEFAULT (datetime('now')));
