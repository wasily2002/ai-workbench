-- R248：邮箱驱动对话。把「往来邮件」当成对话线程，AI 在邮件里回信。
--
-- 为什么不复用 group_messages / ai_messages 当主存储：
--   邮件驱动的对话，正文的唯一权威是那封邮件本身（能导出 eml、能给对方看、能上链存证）。
--   所以会话只存「索引与状态」，消息永远指向 mail_msgs.id；AI 会话 id 只做旁挂，
--   方便在副驾里看到同一段上下文，但删掉它也不会丢对话。
CREATE TABLE IF NOT EXISTS mail_convs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id    INTEGER NOT NULL DEFAULT 0,
  peer_addr     TEXT    NOT NULL DEFAULT '',
  peer_name     TEXT    NOT NULL DEFAULT '',
  subject       TEXT    NOT NULL DEFAULT '',
  thread_key    TEXT    NOT NULL DEFAULT '',   -- 规范化主题（去 Re:/Fw:/[WB] 前缀），同一话题归一条
  ai_session_id INTEGER,                       -- 旁挂的 AI 会话，便于在副驾里看上下文
  ai_enabled    INTEGER NOT NULL DEFAULT 1,
  status        TEXT    NOT NULL DEFAULT 'open',  -- open / answered / closed
  turns         INTEGER NOT NULL DEFAULT 0,    -- AI 已回轮数（防死循环）
  last_in_at    TEXT,
  last_out_at   TEXT,
  last_msg_id   INTEGER,
  created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
  UNIQUE(account_id, thread_key)
);
CREATE INDEX IF NOT EXISTS ix_mail_convs_last ON mail_convs(last_msg_id DESC);
CREATE INDEX IF NOT EXISTS ix_mail_convs_peer ON mail_convs(peer_addr);

CREATE TABLE IF NOT EXISTS mail_conv_msgs (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  conv_id    INTEGER NOT NULL,
  msg_id     INTEGER NOT NULL,
  direction  TEXT    NOT NULL DEFAULT 'in',   -- in 收到 / out 我们发出
  by_ai      INTEGER NOT NULL DEFAULT 0,
  created_at TEXT    NOT NULL DEFAULT (datetime('now')),
  UNIQUE(conv_id, msg_id)
);
CREATE INDEX IF NOT EXISTS ix_mail_conv_msgs_conv ON mail_conv_msgs(conv_id);
