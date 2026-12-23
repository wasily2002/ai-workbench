-- R64.1：分段训练（外部 runner）的运行记录。
-- 为什么单独建表、不用 lora_jobs：
--   lora_jobs 是「一个进程从 0 训到 steps」，服务一重启 `_sweep_stale()` 就把 running 的
--   标成「进程重启中断」。分段训练天生会被杀很多次、每次都被杀是**正常**的，
--   状态必须存在库里、跨进程累积，且不能被启动时的清理逻辑误判。

CREATE TABLE IF NOT EXISTS lora_runs (
  name        TEXT PRIMARY KEY,              -- 逻辑名，如 wb-r64
  base_model  TEXT NOT NULL,
  target_steps INTEGER NOT NULL,
  done_steps  INTEGER NOT NULL DEFAULT 0,
  seg         INTEGER NOT NULL DEFAULT 0,    -- 已经存过几段
  adapter_dir TEXT,                          -- 最新一段的目录（下一段从它续）
  last_loss   REAL,
  status      TEXT NOT NULL DEFAULT 'running',  -- running | done | failed | paused
  err         TEXT,
  started_at  TEXT,
  updated_at  TEXT,
  log         TEXT
);

CREATE INDEX IF NOT EXISTS ix_lora_runs_status ON lora_runs(status, updated_at);
