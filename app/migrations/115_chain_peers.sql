-- R229 联盟节点（真实互联）
-- 只登记「已经明确加进来的节点」，不做自动发现：联盟链在中国大陆的合规口径是
-- 「谁在链上、谁能出块」必须可查，本表就是那份可查的名单。
CREATE TABLE IF NOT EXISTS chain_peers (
  peer_id    TEXT PRIMARY KEY,
  url        TEXT NOT NULL,
  name       TEXT DEFAULT '',
  pubkey     TEXT DEFAULT '',
  role       TEXT DEFAULT 'validator',
  height     INTEGER DEFAULT 0,
  head_hash  TEXT DEFAULT '',
  added_at   TEXT,
  last_seen  TEXT,
  note       TEXT DEFAULT ''
);
