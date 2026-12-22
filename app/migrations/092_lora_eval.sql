-- R63：LoRA 固定留出评测集的结果留档（同一适配器多次评测都留，能看出退步）
CREATE TABLE IF NOT EXISTS lora_evals (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  adapter      TEXT NOT NULL,                 -- 适配器名（不带 lora: 前缀）
  holdout_file TEXT,                          -- 冻结的留出集路径
  total        INTEGER NOT NULL DEFAULT 0,
  passed       INTEGER NOT NULL DEFAULT 0,
  score        REAL,
  tool_acc     REAL,
  reply_hit    REAL,
  seconds      REAL,
  detail_json  TEXT,                          -- 逐条 pass/fail，供页面展开
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_lora_evals ON lora_evals(adapter, id);
