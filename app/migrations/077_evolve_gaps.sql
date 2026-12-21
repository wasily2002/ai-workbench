-- R31：失败进缺口清单，再由本机模型扩写说法补进路由库
CREATE TABLE IF NOT EXISTS evolve_gaps (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  text         TEXT NOT NULL,
  text_key     TEXT NOT NULL,
  guess_tool   TEXT,                      -- 混合路由当时想选的工具（可能就是错的）
  score        REAL,                      -- 当时离阈值差多少
  source       TEXT NOT NULL DEFAULT 'chat',
  n            INTEGER NOT NULL DEFAULT 1, -- 同一句话被撞见几次
  status       TEXT NOT NULL DEFAULT 'open',   -- open | expanded | dismissed
  expanded_json TEXT,                     -- 扩写出来的说法，便于复查
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  UNIQUE(text_key)
);
CREATE INDEX IF NOT EXISTS idx_gaps_status ON evolve_gaps(status, id DESC);
