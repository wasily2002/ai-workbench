-- R61：AI 成员的完整设置（人设/温度/最大长度）+ 长对话滚动摘要
ALTER TABLE chat_members ADD COLUMN persona TEXT;
ALTER TABLE chat_members ADD COLUMN temperature REAL;
ALTER TABLE chat_members ADD COLUMN max_tokens INTEGER;

CREATE TABLE IF NOT EXISTS group_summaries (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id     INTEGER NOT NULL,
  upto_msg_id  INTEGER NOT NULL,
  from_msg_id  INTEGER NOT NULL DEFAULT 0,
  text         TEXT NOT NULL,
  source       TEXT NOT NULL DEFAULT 'extract',   -- model | extract
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_group_summaries ON group_summaries(group_id, upto_msg_id);
