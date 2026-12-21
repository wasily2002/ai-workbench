-- R25 室内空间：楼体场景（平面图可复现，按 seed 生成，plan_json 缓存）
CREATE TABLE IF NOT EXISTS indoor_scenes (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  name          TEXT NOT NULL,
  seed          INTEGER NOT NULL,
  width_m       REAL NOT NULL,
  depth_m       REAL NOT NULL,
  floors        INTEGER NOT NULL,
  plan_digest   TEXT NOT NULL,
  plan_json     TEXT NOT NULL,
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_indoor_scenes_digest ON indoor_scenes(plan_digest);
