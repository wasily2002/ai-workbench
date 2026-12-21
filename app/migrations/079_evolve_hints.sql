-- R34：分级/自检用的"词表偏置"不该只有我手写那 13 行。
-- 从库里的路由按工具统计高频二元组，只留"这一家独有"的词，落成可复算的一层。
CREATE TABLE IF NOT EXISTS evolve_hints (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  tool       TEXT NOT NULL,
  hint       TEXT NOT NULL,
  weight     REAL NOT NULL DEFAULT 0.12,
  n          INTEGER NOT NULL DEFAULT 1,   -- 这个词在该工具的路由里出现几次
  source     TEXT NOT NULL DEFAULT 'learn',
  updated_at TEXT NOT NULL,
  UNIQUE(tool, hint)
);
CREATE INDEX IF NOT EXISTS idx_hints_tool ON evolve_hints(tool);
