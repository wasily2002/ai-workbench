-- R43：中观（室内）→ 微观（厘米级抓取）打通。
-- 工位 = 室内某个房间里那张「可以伸手过去干活」的桌子，是三个尺度的接缝。
CREATE TABLE IF NOT EXISTS micro_benches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  scene_id INTEGER NOT NULL,
  room TEXT NOT NULL,
  floor INTEGER NOT NULL DEFAULT 1,
  label TEXT,
  world_id TEXT,
  lat REAL,
  lon REAL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_micro_benches_room ON micro_benches(scene_id, room);

ALTER TABLE micro_tasks ADD COLUMN bench_id INTEGER;
