-- 051 值班表：SLA 升级后按级别自动派给当班人
CREATE TABLE IF NOT EXISTS oncall_roster (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    level      INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    start_at   TEXT    NOT NULL,
    end_at     TEXT    NOT NULL,
    note       TEXT    DEFAULT '',
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_oncall_window ON oncall_roster(level, start_at, end_at);
