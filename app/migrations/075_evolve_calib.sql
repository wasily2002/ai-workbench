-- R30 阈值标定：按工具学一个下限 + 一个"领先多少才敢用"的间距
CREATE TABLE IF NOT EXISTS evolve_calib (
  tool       TEXT PRIMARY KEY,          -- '*' = 全局兜底
  floor      REAL NOT NULL,             -- 最近邻分数下限
  margin     REAL NOT NULL,             -- 与第二名的间距下限
  n_pos      INTEGER NOT NULL DEFAULT 0,
  n_neg      INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
