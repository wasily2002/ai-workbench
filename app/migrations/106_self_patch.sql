-- R195：AI 自己改代码的「补丁闸门」
-- 一条补丁 = 若干 (文件, 原文片段, 新文片段)。必须：唯一命中原文 → 副本上验证 → 用户确认 → 备份后落盘
-- → 落盘后编译再校一遍 → 失败自动回滚。任何一步不过就停在那一步，不往下走。
CREATE TABLE IF NOT EXISTS self_patch (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  why           TEXT,
  edits_json    TEXT NOT NULL,
  status        TEXT DEFAULT 'proposed',   -- proposed / verified / applied / rejected / failed / rolled_back
  verify_json   TEXT,
  backup_dir    TEXT,
  session_id    INTEGER,
  source_text   TEXT,
  created_at    TEXT,
  applied_at    TEXT,
  rolled_back_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_self_patch_status ON self_patch(status);
