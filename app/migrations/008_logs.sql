CREATE TABLE IF NOT EXISTS operation_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, op_type TEXT, undo_token TEXT, payload_json TEXT,
  expires_at TEXT, created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT, action TEXT, ref TEXT, detail TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS callback_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT, payload TEXT,
  created_at TEXT DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS mcp_call_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, tool TEXT, args TEXT, result TEXT,
  created_at TEXT DEFAULT (datetime('now')));
