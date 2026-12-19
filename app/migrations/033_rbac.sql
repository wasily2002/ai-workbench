CREATE TABLE IF NOT EXISTS approval_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, ref_id INTEGER,
  requester_id INTEGER, approver_id INTEGER, status TEXT DEFAULT 'pending',
  comment TEXT, created_at TEXT DEFAULT (datetime('now')), decided_at TEXT);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT, target_type TEXT, target_id INTEGER, reporter_id INTEGER,
  reason TEXT, status TEXT DEFAULT 'open', created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS tickets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, subject TEXT, body TEXT,
  status TEXT DEFAULT 'open', assignee_id INTEGER, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT);
INSERT OR IGNORE INTO roles(name, permissions) VALUES ('admin', '["*"]'), ('creator', '["dataset:create","effect:install","order:create"]'), ('buyer', '["order:create","dataset:compute"]');
