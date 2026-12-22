-- R58：群红包 + 钱包
-- 群里发红包要有账：谁发了多少、谁抢到几分、超时没抢完的退给谁。
-- 钱用「分」存整数，永远不要用浮点存钱。

ALTER TABLE chat_members ADD COLUMN balance_cents INTEGER NOT NULL DEFAULT 10000;

CREATE TABLE IF NOT EXISTS group_redpackets(
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id     INTEGER NOT NULL,
  sender_mid   INTEGER,
  total_cents  INTEGER NOT NULL,
  count        INTEGER NOT NULL,
  remain_cents INTEGER NOT NULL,
  remain_count INTEGER NOT NULL,
  kind         TEXT NOT NULL DEFAULT 'random',   -- random 拼手气 / equal 均分
  blessing     TEXT,
  created_at   TEXT NOT NULL,
  expires_at   TEXT,
  refunded_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_rp_group ON group_redpackets(group_id, id DESC);

CREATE TABLE IF NOT EXISTS group_redpacket_claims(
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  rp_id      INTEGER NOT NULL,
  member_id  INTEGER NOT NULL,
  cents      INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(rp_id, member_id)
);

CREATE INDEX IF NOT EXISTS idx_rpc_rp ON group_redpacket_claims(rp_id, id DESC);
