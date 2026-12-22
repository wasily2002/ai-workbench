-- R59：群任务卡
-- 群里 @AI 干完活，结论散在几十条消息里翻不回去。任务卡把「谁接的、做到哪步、产出是什么」
-- 钉成一张可追踪的卡：一张卡一条时间线，消息只是它的证据。

CREATE TABLE IF NOT EXISTS group_tasks(
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id    INTEGER NOT NULL,
  title       TEXT NOT NULL,
  brief       TEXT,
  owner_mid   INTEGER,
  status      TEXT NOT NULL DEFAULT 'todo',    -- todo / doing / blocked / done
  priority    TEXT NOT NULL DEFAULT 'normal',  -- low / normal / high
  due_at      TEXT,
  created_by  INTEGER,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_task_group ON group_tasks(group_id, status, id DESC);

CREATE TABLE IF NOT EXISTS group_task_events(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id    INTEGER NOT NULL,
  kind       TEXT NOT NULL,     -- created / accepted / status / note / ask / reply
  text       TEXT,
  member_id  INTEGER,
  message_id INTEGER,           -- 关联到哪条群消息（证据）
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tev_task ON group_task_events(task_id, id);
