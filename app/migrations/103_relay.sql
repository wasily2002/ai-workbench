-- R88：中继（relay）——让 NAT 后面的节点也能收事件。
--
-- 问题的形状：R84–R87 的撤回投递是 **push**，接收方必须有一个能被发件方访问的
-- URL。真实部署里，家用机在 NAT 后、云侧入站要单独放行，两边经常都不满足
-- （R87 实测：双向不可达）。push 的前提是"我能找到你"，而 NAT 恰恰取消了这件事。
--
-- 中继把方向反过来：两端都只**出站**连中继，发件方 publish、收件方 long-poll。
-- 中继不认识任何人、不持有私钥、不改信封，只按 seq 排队——所以"谁撤回的"
-- 仍然由原始签名决定，中继既是单点（可用性风险）也是哑管道（零信任面）。
CREATE TABLE IF NOT EXISTS relay_events (
  seq          INTEGER PRIMARY KEY AUTOINCREMENT,
  from_did     TEXT NOT NULL,
  link_id      INTEGER,
  ref          TEXT,                       -- from_did:link_id，用于去重
  payload_json TEXT NOT NULL,              -- 原始签名信封，一个字节都不改
  created_at   TEXT DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_relay_events_ref ON relay_events(ref);
CREATE INDEX IF NOT EXISTS idx_relay_events_seq ON relay_events(seq);

-- 收件方自己的游标（每节点一份）：只有"读到哪了"，没有"谁订阅了谁"。
CREATE TABLE IF NOT EXISTS relay_cursor (
  id         INTEGER PRIMARY KEY CHECK (id = 1),
  seq        INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT
);
