-- R28 自我进化：交互样本 → 学到的路由 → 固定基准上的对比结论
CREATE TABLE IF NOT EXISTS evolve_samples (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  text       TEXT NOT NULL,              -- 用户原话
  text_key   TEXT NOT NULL,              -- 规范化键（去标点空白、小写）
  tool       TEXT NOT NULL,              -- 实际/期望调用的技能
  args_json  TEXT,
  ok         INTEGER NOT NULL DEFAULT 1, -- 0 = 失败样本（负样本）
  source     TEXT,                       -- run / log / manual
  session_id INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evolve_samples_key ON evolve_samples(text_key, tool);

CREATE TABLE IF NOT EXISTS learned_routes (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  text_key    TEXT NOT NULL UNIQUE,
  sample_text TEXT NOT NULL,             -- 保留一句原话，模糊匹配用
  tool        TEXT NOT NULL,
  args_json   TEXT,
  hits        INTEGER NOT NULL DEFAULT 1,
  weight      REAL NOT NULL DEFAULT 1,
  updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evolve_runs (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  baseline_json  TEXT,
  evolved_json   TEXT,
  dataset_digest TEXT,
  created_at     TEXT NOT NULL
);
