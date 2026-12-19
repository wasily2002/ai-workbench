-- 050 站内通知：SLA 临近/超时/升级给 ops 值班人发站内信
CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    kind       TEXT    NOT NULL,
    title      TEXT    NOT NULL,
    body       TEXT    DEFAULT '',
    link       TEXT    DEFAULT '',
    ref_type   TEXT    DEFAULT '',
    ref_id     INTEGER,
    dedupe_key TEXT    DEFAULT '',
    read_at    TEXT,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_dedupe
    ON notifications(user_id, dedupe_key) WHERE dedupe_key <> '';

CREATE INDEX IF NOT EXISTS idx_notifications_user
    ON notifications(user_id, read_at, id);

CREATE INDEX IF NOT EXISTS idx_notifications_ref
    ON notifications(ref_type, ref_id);
