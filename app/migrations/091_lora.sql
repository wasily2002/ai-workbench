-- R62：真 LoRA 微调 —— 数据 → 训练任务 → 适配器 → 激活
CREATE TABLE IF NOT EXISTS lora_jobs (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  base_model   TEXT NOT NULL,                 -- 基座目录（HF 格式）
  dataset      TEXT,                          -- 训练集 jsonl 路径
  samples      INTEGER NOT NULL DEFAULT 0,
  status       TEXT NOT NULL DEFAULT 'queued',-- queued | running | done | failed | canceled
  step         INTEGER NOT NULL DEFAULT 0,
  steps        INTEGER NOT NULL DEFAULT 0,
  loss         REAL,
  adapter_dir  TEXT,
  log          TEXT,
  err          TEXT,
  created_at   TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS lora_adapters (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL UNIQUE,          -- lora:<name>，模型下拉里就靠这个前缀路由
  base_model   TEXT NOT NULL,
  dir          TEXT NOT NULL,
  samples      INTEGER NOT NULL DEFAULT 0,
  steps        INTEGER NOT NULL DEFAULT 0,
  final_loss   REAL,
  job_id       INTEGER,
  note         TEXT,
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_lora_jobs ON lora_jobs(status, id);
