-- 066_ai_organize.sql
-- 文件查看与 AI 整理：记录每次整理的结论与执行结果，便于回溯与撤销依据。

CREATE TABLE IF NOT EXISTS ai_organize_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id   TEXT,
    world_id    TEXT,
    mode        TEXT NOT NULL DEFAULT 'analyze',   -- analyze / apply
    dry_run     INTEGER NOT NULL DEFAULT 1,
    issues      INTEGER NOT NULL DEFAULT 0,
    applied     INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ai_organize_runs_tenant ON ai_organize_runs(tenant_id, id);

-- 查看器插件的安装来源，便于区分"AI 自动装的"和用户自己装的
CREATE TABLE IF NOT EXISTS viewer_installs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id   TEXT NOT NULL DEFAULT '',
    plugin_id   TEXT NOT NULL,
    file_id     INTEGER,
    reason      TEXT,
    auto        INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_viewer_installs ON viewer_installs(tenant_id, plugin_id, file_id);
