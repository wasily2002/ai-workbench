-- 053_universe_v2.sql
-- 阶段 A：宇宙语义基础表 + 既有表补列（全部幂等）

-- 1) universe_worlds 加 node_id 维度
ALTER TABLE universe_worlds ADD COLUMN node_id TEXT DEFAULT 'local';

-- 2) worlds 补列（表已存在，仅扩展，不重建）
ALTER TABLE worlds ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE worlds ADD COLUMN visibility TEXT DEFAULT 'private';
ALTER TABLE worlds ADD COLUMN forked_from TEXT;
ALTER TABLE worlds ADD COLUMN parent_world_id TEXT;
ALTER TABLE worlds ADD COLUMN created_by INTEGER;
-- sqlite 的 ADD COLUMN 不允许非常量默认值（datetime('now') 会报
-- "Cannot add a column with non-constant default"），所以这里的 updated_at 只加列，
-- 由后面的 UPDATE 回填；写入路径都显式设置 updated_at。
ALTER TABLE worlds ADD COLUMN updated_at TEXT;
UPDATE worlds SET updated_at = COALESCE(created_at, datetime('now')) WHERE updated_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_worlds_tenant ON worlds(tenant_id);
CREATE INDEX IF NOT EXISTS idx_worlds_visibility ON worlds(visibility);

-- 3) world_members
CREATE TABLE IF NOT EXISTS world_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    world_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    role TEXT DEFAULT 'member',
    joined_at TEXT DEFAULT (datetime('now')),
    UNIQUE(world_id, user_id)
);

-- 4) world_events
CREATE TABLE IF NOT EXISTS world_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    world_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT DEFAULT '{}',
    actor INTEGER,
    hash TEXT,
    prev_hash TEXT,
    origin_node TEXT DEFAULT 'local',
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_world_events_world ON world_events(world_id, id);

-- 5) world_subscriptions
CREATE TABLE IF NOT EXISTS world_subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    world_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    endpoint TEXT,
    subscribed_by INTEGER,
    subscribed_at TEXT DEFAULT (datetime('now')),
    UNIQUE(world_id, node_id)
);

-- 6) fork_records
CREATE TABLE IF NOT EXISTS fork_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_world_id TEXT NOT NULL,
    child_world_id TEXT NOT NULL,
    forked_by INTEGER,
    forked_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_fork_parent ON fork_records(parent_world_id);

-- 7) relay_failures
CREATE TABLE IF NOT EXISTS relay_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target TEXT,
    kind TEXT,
    error TEXT,
    node_id TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

-- 8) lww_state（HLC 覆盖写语义）
CREATE TABLE IF NOT EXISTS lww_state (
    collection TEXT NOT NULL,
    item TEXT NOT NULL,
    value_json TEXT,
    hlc TEXT,
    node_id TEXT,
    updated_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY(collection, item)
);

-- 9) nodes 补 node_id 列（表已存在；sqlite 无 IF NOT EXISTS 的 ALTER，
--    重复执行由 db.apply_migrations 的 duplicate column 静默跳过兜底）
ALTER TABLE nodes ADD COLUMN node_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_nodes_node_id ON nodes(node_id);
