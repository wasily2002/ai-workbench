-- R84：撤回从"拉清单"升级为"推事件"。
-- node_subs：别的节点订阅我的撤回事件（对方给出自己的 did 与回调地址）。
-- foreign_revocations：我收到的、别人家的撤回事件（本地缓存 → 验签时不必远程调用）。
-- 注意主键是 (from_did, link_id)：link_id 只在"产生它的节点"里唯一，
-- 跨节点同号不会互相覆盖，也不会互相判死（R83 踩过的坑）。
CREATE TABLE IF NOT EXISTS node_subs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  node_did      TEXT NOT NULL,
  callback      TEXT NOT NULL,
  since_seq     INTEGER NOT NULL DEFAULT 0,
  created_at    TEXT NOT NULL DEFAULT (datetime('now')),
  last_push_at  TEXT,
  last_push_ok  INTEGER,
  last_error    TEXT,
  UNIQUE(node_did, callback)
);

CREATE TABLE IF NOT EXISTS foreign_revocations (
  from_did        TEXT NOT NULL,
  link_id         INTEGER NOT NULL,
  world_id        TEXT,
  ledger_seq      INTEGER,
  event_hash      TEXT,
  event_signature TEXT,
  revoked_at      TEXT,
  received_at     TEXT NOT NULL DEFAULT (datetime('now')),
  source          TEXT,
  PRIMARY KEY (from_did, link_id)
);

CREATE INDEX IF NOT EXISTS ix_foreign_rev_received ON foreign_revocations(received_at);
CREATE INDEX IF NOT EXISTS ix_node_subs_did ON node_subs(node_did);
