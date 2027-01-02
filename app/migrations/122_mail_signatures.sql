-- R250 邮件客户端补齐：签名（Foxmail 的「签名管理」）
CREATE TABLE IF NOT EXISTS mail_signatures (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL,
  html        TEXT NOT NULL DEFAULT '',
  is_default  INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
