-- 067_chain_snapshots.sql
-- 链上快照：把「引擎对外发布的星体图」落成一条可校验、离线可读的发布记录。
-- 说明：这里存的是渲染描述符（kind/seed/size/投影方式/版本）与它的 SHA-256，
-- 客户端按描述符重放即可得到同一张图；因此 sha256 既可用作校验，也可用作缓存键。

CREATE TABLE IF NOT EXISTS chain_snapshots (
    world_id      TEXT PRIMARY KEY,
    block         INTEGER NOT NULL,
    sha256        TEXT NOT NULL,
    snapshot_at   TEXT NOT NULL,
    spec_json     TEXT NOT NULL,
    published_by  INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_chain_snapshots_block ON chain_snapshots(block DESC);
