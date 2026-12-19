-- 054_tenants.sql
-- 阶段 B：多租户（一个用户可属于多个租户，X-Tenant-Id 切换）
-- 注意：所有 ALTER 只用常量默认值，sqlite 不允许 ADD COLUMN 带 datetime('now') 这类非常量默认。
CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT UNIQUE,
    plan_id TEXT,
    status TEXT DEFAULT 'active',
    data_residency TEXT DEFAULT 'cn',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS tenant_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    role TEXT DEFAULT 'member',
    joined_at TEXT DEFAULT (datetime('now')),
    UNIQUE(tenant_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_tenant_members_user ON tenant_members(user_id);
CREATE TABLE IF NOT EXISTS user_tenant_context (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    current_tenant_id TEXT,
    UNIQUE(user_id)
);

-- 存量业务表补 tenant_id（默认 'default' 兼容既有数据；重复列由 apply_migrations 静默跳过）
ALTER TABLE files ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE orders ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE contracts ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE compliance_packs ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE compliance_snapshots ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE compute_jobs ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE compute_tasks ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE datasets ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE invoices ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE payments ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE collections ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE captures ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE notifications ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE tickets ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE reports ADD COLUMN tenant_id TEXT DEFAULT 'default';
ALTER TABLE audit_auth ADD COLUMN tenant_id TEXT DEFAULT 'default';

-- 默认租户（存量数据归属）+ 存量用户挂进默认租户
INSERT OR IGNORE INTO tenants(id, name, plan_id, data_residency) VALUES ('default', '默认租户', 'free', 'cn');
UPDATE files SET tenant_id='default' WHERE tenant_id IS NULL;
