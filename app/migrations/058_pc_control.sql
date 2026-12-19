-- 058_pc_control.sql
-- 阶段 D：PC 控制审计（所有文件/命令操作落库，便于回溯）
CREATE TABLE IF NOT EXISTS pc_control_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    detail TEXT,
    user_id INTEGER,
    created_at TEXT DEFAULT (datetime('now'))
);
