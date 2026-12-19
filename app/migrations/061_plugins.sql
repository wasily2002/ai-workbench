-- 061_plugins.sql
-- L3 仿真插件系统：plugins 注册表 + 租户安装 + 权限 + 审计事件
-- 兼容：不修改 files/worlds/world_library 既有表

CREATE TABLE IF NOT EXISTS plugins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_id TEXT NOT NULL,
    version TEXT NOT NULL,
    type TEXT NOT NULL,                    -- sim / view / asset / tool
    name TEXT DEFAULT '',
    manifest_json TEXT NOT NULL,
    content_hash TEXT DEFAULT '',
    source TEXT DEFAULT 'builtin',         -- builtin / local / registry
    installed_by INTEGER,
    installed_at TEXT DEFAULT (datetime('now')),
    status TEXT DEFAULT 'available',       -- available / deprecated / blocked
    UNIQUE(plugin_id, version)
);
CREATE INDEX IF NOT EXISTS idx_plugins_pid ON plugins(plugin_id);
CREATE INDEX IF NOT EXISTS idx_plugins_type ON plugins(type);

CREATE TABLE IF NOT EXISTS plugin_installs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    plugin_id TEXT NOT NULL,
    version TEXT NOT NULL,
    enabled INTEGER DEFAULT 0,
    world_id TEXT,
    config_json TEXT DEFAULT '{}',
    installed_by INTEGER,
    installed_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    UNIQUE(tenant_id, plugin_id)
);
CREATE INDEX IF NOT EXISTS idx_pinst_tenant ON plugin_installs(tenant_id);
CREATE INDEX IF NOT EXISTS idx_pinst_enabled ON plugin_installs(enabled);

CREATE TABLE IF NOT EXISTS plugin_permissions (
    plugin_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT '',
    permission TEXT NOT NULL,
    granted_by INTEGER,
    granted_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (plugin_id, tenant_id, permission)
);

CREATE TABLE IF NOT EXISTS plugin_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_id TEXT NOT NULL,
    world_id TEXT,
    tenant_id TEXT,
    event_type TEXT NOT NULL,
    payload_json TEXT DEFAULT '{}',
    ts TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pev_plugin ON plugin_events(plugin_id, id);
CREATE INDEX IF NOT EXISTS idx_pev_world ON plugin_events(world_id, id);
