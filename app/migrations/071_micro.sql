-- R26 微观：抓放任务（每次规划落一行，含是否抓住、最大末端误差、计划摘要）
CREATE TABLE IF NOT EXISTS micro_tasks (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  kind          TEXT NOT NULL DEFAULT 'pick',
  start_json    TEXT NOT NULL,
  goal_json     TEXT NOT NULL,
  boxes_json    TEXT,
  ok            INTEGER NOT NULL DEFAULT 0,
  grasp_ok      INTEGER NOT NULL DEFAULT 0,
  max_err_mm    REAL,
  reason        TEXT,
  plan_digest   TEXT,
  plan_json     TEXT NOT NULL,
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_micro_tasks_created ON micro_tasks(created_at DESC);
