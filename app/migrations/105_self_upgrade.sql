-- R194：AI 自升级提案。所有"我要给自己加点什么"都先落成一条提案（status=proposed），
-- 只有用户点确认才 apply；apply 会留下 version_id，随时能回滚到上一版。
CREATE TABLE IF NOT EXISTS self_upgrade (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  kind        TEXT NOT NULL,              -- kw | persona | default | note
  title       TEXT NOT NULL,
  payload_json TEXT NOT NULL,             -- 各类自己的结构，见 self_upgrade.py
  why         TEXT,                       -- 为什么要这么改（给用户看的依据）
  status      TEXT NOT NULL DEFAULT 'proposed',   -- proposed | applied | rejected | rolled_back
  version_id  INTEGER,                    -- kw 类生效后生成的 router 版本号
  prev_version_id INTEGER,               -- apply 前的 active 版本，用于回滚
  session_id  INTEGER,
  source_text TEXT,                       -- 触发它的那句原话
  created_at  TEXT NOT NULL,
  applied_at  TEXT
);

CREATE INDEX IF NOT EXISTS ix_self_upgrade_status ON self_upgrade(status, id DESC);

-- 已生效的设定（人格 / 默认参数）走 settings 表，key 前缀 selfup.
