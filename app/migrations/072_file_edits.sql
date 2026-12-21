-- R27 本机文件编辑审计：改了什么、改前改后多大、备份在哪
CREATE TABLE IF NOT EXISTS file_edits (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  path          TEXT NOT NULL,
  action        TEXT NOT NULL,          -- create / write / mkdir
  bytes_before  INTEGER NOT NULL DEFAULT 0,
  bytes_after   INTEGER NOT NULL DEFAULT 0,
  digest_before TEXT,
  digest_after  TEXT,
  backup_path   TEXT,
  actor         TEXT,
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_file_edits_path ON file_edits(path, id DESC);
