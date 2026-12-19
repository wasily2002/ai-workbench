-- P6-5 可验证世界账本：事件链改为可重算、可跨节点校验
-- 旧行的 hash 输入里含未落库的 ts，无法复算，需由 scripts/ledger_backfill.py 重建。

ALTER TABLE world_events ADD COLUMN seq INTEGER;
ALTER TABLE world_events ADD COLUMN body_json TEXT;
ALTER TABLE world_events ADD COLUMN signature TEXT;
ALTER TABLE world_events ADD COLUMN did TEXT;
ALTER TABLE world_events ADD COLUMN chain_version INTEGER NOT NULL DEFAULT 1;

-- 每世界头指针：追加事件时用 head_hash 做乐观并发（CAS），避免两个写入者接到同一条链上
CREATE TABLE IF NOT EXISTS world_heads (
    world_id    TEXT PRIMARY KEY,
    seq         INTEGER NOT NULL DEFAULT 0,
    head_hash   TEXT NOT NULL DEFAULT '0000000000000000000000000000000000000000000000000000000000000000',
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_world_events_world_seq ON world_events(world_id, seq);
CREATE INDEX IF NOT EXISTS idx_world_events_world_prev ON world_events(world_id, prev_hash);
