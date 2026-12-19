CREATE TABLE IF NOT EXISTS dataset_registrations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id INTEGER NOT NULL, authority TEXT,
  registration_id TEXT, cert_hash TEXT, status TEXT DEFAULT 'submitted', cert_path TEXT,
  submitted_at TEXT DEFAULT (datetime('now')), registered_at TEXT, response_json TEXT);
CREATE INDEX IF NOT EXISTS idx_dsreg_dataset ON dataset_registrations(dataset_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_dsreg_regid ON dataset_registrations(registration_id);
