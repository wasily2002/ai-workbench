-- R52：群聊（把 AI 拉进群，在聊天里直接让它干活）
-- 用户看到的那个视频：把 Codex 拉进群聊，@ 一下就能用。这里做成同一件事的本机版：
-- 一个群里有「人」和「AI 员工」，AI 员工各自绑一个 ai_session（复用副驾的技能规划与进化样本）。
CREATE TABLE IF NOT EXISTS chat_groups (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  topic TEXT,                         -- 群公告/这一群干什么用
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS chat_members (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'human', -- human / ai
  name TEXT NOT NULL,
  model TEXT,                         -- AI 员工用的权重（NULL = 跟随全局，见 R51）
  session_id INTEGER,                 -- AI 员工背后的 ai_sessions.id
  hue INTEGER NOT NULL DEFAULT 210,   -- 头像色相，纯前端用
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_chat_members_name ON chat_members(group_id, name);
CREATE INDEX IF NOT EXISTS ix_chat_members_group ON chat_members(group_id);

CREATE TABLE IF NOT EXISTS group_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id INTEGER NOT NULL,
  member_id INTEGER,                  -- 谁说的（human 或 ai 成员）
  role TEXT NOT NULL DEFAULT 'human', -- human / ai / system
  content TEXT NOT NULL,
  meta_json TEXT,                     -- AI 的 tools / model / elapsed_ms
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_group_messages_group ON group_messages(group_id, id);
