-- 059_world_library.sql
-- 世界图书馆引擎：世界 = 星球 = 图书馆；世界只存 file 引用，不复制二进制。
-- 兼容：files.tenant_id 若已存在，apply_migrations 会跳过 duplicate column。

ALTER TABLE files ADD COLUMN tenant_id TEXT DEFAULT 'default';

CREATE TABLE IF NOT EXISTS world_library_settings (
    world_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    kind TEXT DEFAULT 'library',               -- library / community / fork
    is_default_library INTEGER DEFAULT 0,      -- 每个租户唯一 1 个
    auto_include_new_files INTEGER DEFAULT 1,  -- 新导入文件自动进默认图书馆
    root_path TEXT DEFAULT '/',
    manifest_hash TEXT DEFAULT '',
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_wls_default_tenant
    ON world_library_settings(tenant_id)
    WHERE is_default_library = 1;
CREATE INDEX IF NOT EXISTS idx_wls_tenant ON world_library_settings(tenant_id);

CREATE TABLE IF NOT EXISTS world_file_refs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    world_id TEXT NOT NULL,
    file_id INTEGER NOT NULL,
    added_by INTEGER,
    added_at TEXT DEFAULT (datetime('now')),
    pinned INTEGER DEFAULT 0,
    note TEXT DEFAULT '',
    UNIQUE(world_id, file_id)
);
CREATE INDEX IF NOT EXISTS idx_wfr_world ON world_file_refs(world_id);
CREATE INDEX IF NOT EXISTS idx_wfr_file ON world_file_refs(file_id);
