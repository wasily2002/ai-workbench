CREATE TABLE IF NOT EXISTS data_assessments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id INTEGER NOT NULL, assessor_id INTEGER,
  assessment_type TEXT DEFAULT 'important_data', conclusion TEXT, report_json TEXT,
  report_hash TEXT, created_at TEXT DEFAULT (datetime('now')), completed_at TEXT);
CREATE INDEX IF NOT EXISTS idx_da_dataset ON data_assessments(dataset_id);
