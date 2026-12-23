-- R85：撤回推送改成"队列 + 重试 + 转发"，撤链接口不再被订阅者拖慢。
-- ref 是 `from_did:link_id`：跨节点的同号靠它分开（R83/R84 的命名空间教训）。
CREATE TABLE IF NOT EXISTS push_jobs (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  ref          TEXT NOT NULL,
  callback     TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  attempts     INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 5,
  next_at      TEXT NOT NULL DEFAULT (datetime('now')),
  status       TEXT NOT NULL DEFAULT 'pending',
  last_error   TEXT,
  created_at   TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_push_jobs_due ON push_jobs(status, next_at);
CREATE INDEX IF NOT EXISTS ix_push_jobs_ref ON push_jobs(ref, status);
