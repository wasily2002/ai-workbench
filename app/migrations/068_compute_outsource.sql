-- 068_compute_outsource.sql
-- 算力外包（R22）：把「一块地块 / 一张高程瓦片」变成可公开领取、可校验、可记分的任务单。
-- 关键点：
--   1) 任务单必须**自带可复现的输入**（spec_json），任何人拿同一份 spec 都能算出同一份结果；
--   2) spec 与 result 各自取 SHA-256 摘要，节点对 spec 摘要签名——签名只证明「谁算的」，摘要才是「算得对不对」；
--   3) 平台按抽样率真的重算一遍（不是信任声明），首单 100%、稳定节点降到 5%；
--   4) 发的是**积分**不是币：只在本工作台内兑换优先级 / 算力额度，可撤销、不可转移。

ALTER TABLE compute_tasks ADD COLUMN spec_json     TEXT;    -- 任务单：kind + 全部输入参数
ALTER TABLE compute_tasks ADD COLUMN spec_digest   TEXT;    -- sha256(canonical spec)
ALTER TABLE compute_tasks ADD COLUMN result_digest TEXT;    -- sha256(canonical result payload)
ALTER TABLE compute_tasks ADD COLUMN node_id       TEXT;    -- 领取任务的志愿节点（工作台 ID）
ALTER TABLE compute_tasks ADD COLUMN units         INTEGER DEFAULT 0;   -- 难度权重（按 spec 估）
ALTER TABLE compute_tasks ADD COLUMN verify_state  TEXT DEFAULT 'unclaimed';
-- unclaimed / claimed / verified / mismatched / sampled_ok / sampled_bad / rejected
ALTER TABLE compute_tasks ADD COLUMN verify_note   TEXT;
ALTER TABLE compute_tasks ADD COLUMN claimed_at    TEXT;
ALTER TABLE compute_tasks ADD COLUMN submitted_at  TEXT;

CREATE INDEX IF NOT EXISTS idx_compute_tasks_spec ON compute_tasks(spec_digest);

-- 积分账本（append-only，余额冗余在最后一行，便于排行）
CREATE TABLE IF NOT EXISTS compute_credits (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    node_id  TEXT NOT NULL,
    delta    INTEGER NOT NULL,
    balance  INTEGER NOT NULL,
    reason   TEXT NOT NULL,       -- submit_ok / sampled_bonus / mismatch / rejected / dispute_lost
    task_id  INTEGER,
    detail   TEXT,
    at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_compute_credits_node ON compute_credits(node_id);
CREATE INDEX IF NOT EXISTS idx_compute_credits_task ON compute_credits(task_id);

-- 节点信誉：抽样率与积分都从这里派生，避免每次都扫账本
CREATE TABLE IF NOT EXISTS compute_nodes (
    node_id       TEXT PRIMARY KEY,
    label         TEXT,
    public_key    TEXT,           -- ed25519 公钥（hex），用于验签
    submitted     INTEGER NOT NULL DEFAULT 0,
    passed        INTEGER NOT NULL DEFAULT 0,
    failed        INTEGER NOT NULL DEFAULT 0,
    credit        INTEGER NOT NULL DEFAULT 0,
    sample_rate   REAL NOT NULL DEFAULT 1.0,
    first_seen    TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen     TEXT
);
