-- 055_billing.sql
-- 阶段 B：套餐 / 订阅 / 支付方式 / 用量与配额告警
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    monthly_price_cents INTEGER DEFAULT 0,
    currency TEXT DEFAULT 'CNY',
    quota_json TEXT DEFAULT '{}',
    features_json TEXT DEFAULT '{}',
    sort_order INTEGER DEFAULT 0,
    active INTEGER DEFAULT 1
);
INSERT OR IGNORE INTO plans(id, name, monthly_price_cents, quota_json, sort_order) VALUES
('free', '免费版', 0,
 '{"ask": 100, "storage_gb": 1, "compute_units": 1000, "tokens": 100000}', 1),
('pro', '专业版', 9900,
 '{"ask": 5000, "storage_gb": 50, "compute_units": 50000, "tokens": 5000000}', 2),
('team', '团队版', 29900,
 '{"ask": 20000, "storage_gb": 200, "compute_units": 200000, "tokens": 20000000}', 3),
('enterprise', '企业版', 99900,
 '{"ask": 100000, "storage_gb": 1000, "compute_units": 1000000, "tokens": 100000000}', 4);

CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    status TEXT DEFAULT 'active',
    period_start TEXT,
    period_end TEXT,
    payment_method_id TEXT,
    auto_renew INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_sub_tenant ON subscriptions(tenant_id);

CREATE TABLE IF NOT EXISTS payment_methods (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    provider TEXT,
    masked TEXT,
    is_default INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS usage_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    quantity REAL NOT NULL,
    unit TEXT,
    source TEXT,
    ref_id TEXT,
    ts TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_usage_tenant_metric_ts ON usage_records(tenant_id, metric, ts);

CREATE TABLE IF NOT EXISTS usage_daily (
    tenant_id TEXT NOT NULL,
    date TEXT NOT NULL,
    metric TEXT NOT NULL,
    total REAL DEFAULT 0,
    updated_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY(tenant_id, date, metric)
);

CREATE TABLE IF NOT EXISTS quota_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    threshold_pct INTEGER,
    alert_date TEXT DEFAULT (date('now')),
    notified_at TEXT DEFAULT (datetime('now')),
    UNIQUE(tenant_id, metric, threshold_pct, alert_date)
);
