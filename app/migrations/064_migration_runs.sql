-- 064：迁移耗时记录（驾驶舱「值班面板」用）
-- 每次 apply_migrations 执行一条记录，供迁移耗时曲线与失败排查
CREATE TABLE IF NOT EXISTS migration_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  version TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  duration_ms INTEGER,
  ok INTEGER NOT NULL DEFAULT 1,
  error TEXT
);
CREATE INDEX IF NOT EXISTS idx_migration_runs_version ON migration_runs(version, started_at DESC);
