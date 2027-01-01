-- R225 门牌号（邮件地址）+ 区块链存证/联盟链
--
-- 设计边界（合规优先，见 app/chain_core.py 顶部说明）：
--   · 链上只存「登记元数据 + 摘要（SM3）」，不存邮件正文/附件原文 —— 最小必要；
--   · 不发币、不挖矿、不做资产交易撮合，交易种类白名单写死；
--   · 全部数据落本机 workspace（同一 SQLite），无出境外联；
--   · 审计留痕独立成表，保留期不少于 180 天（网络安全法第 21 条口径）。
CREATE TABLE IF NOT EXISTS chain_nodes(
  node_id    TEXT PRIMARY KEY,
  name       TEXT,
  pubkey     TEXT NOT NULL,
  alg        TEXT DEFAULT 'ed25519',
  is_self    INTEGER DEFAULT 0,
  role       TEXT DEFAULT 'full',
  endpoint   TEXT,
  added_at   TEXT DEFAULT (datetime('now'))
);

-- 门牌号：addr 形如 zhangsan@wb，全局唯一，不可转让；撤销后进入终态。
-- 本地表是「物化视图」，权威状态由链上 addr_register / addr_revoke 交易决定，
-- verify_chain 会重放交易核对这张表，对不上就报 state_mismatch。
CREATE TABLE IF NOT EXISTS chain_addresses(
  addr           TEXT PRIMARY KEY,
  display_name   TEXT,
  owner_id       INTEGER DEFAULT 0,
  owner_pubkey   TEXT,
  status         TEXT DEFAULT 'active',
  created_height INTEGER,
  revoked_height INTEGER,
  created_at     TEXT DEFAULT (datetime('now')),
  note           TEXT
);
CREATE INDEX IF NOT EXISTS idx_chain_addr_owner ON chain_addresses(owner_id);

CREATE TABLE IF NOT EXISTS chain_txs(
  txid          TEXT PRIMARY KEY,
  kind          TEXT NOT NULL,
  ts            TEXT NOT NULL,
  actor         TEXT,
  payload       TEXT NOT NULL,
  digest        TEXT NOT NULL,
  sig           TEXT,
  signer_pubkey TEXT,
  status        TEXT DEFAULT 'pending',
  reject_reason TEXT,
  audit         TEXT,
  height        INTEGER,
  idx           INTEGER,
  block_hash    TEXT
);
CREATE INDEX IF NOT EXISTS idx_chain_txs_height ON chain_txs(height);
CREATE INDEX IF NOT EXISTS idx_chain_txs_kind ON chain_txs(kind, ts);

CREATE TABLE IF NOT EXISTS chain_blocks(
  height     INTEGER PRIMARY KEY,
  hash       TEXT NOT NULL UNIQUE,
  prev_hash  TEXT NOT NULL,
  merkle     TEXT NOT NULL,
  ts         TEXT NOT NULL,
  tx_count   INTEGER NOT NULL,
  proposer   TEXT,
  alg        TEXT DEFAULT 'ed25519',
  nonce      TEXT,
  sig        TEXT,
  created_at TEXT DEFAULT (datetime('now'))
);

-- 审计留痕：发信审核、门牌号登记、出块、校验、备案变更都写这里
CREATE TABLE IF NOT EXISTS chain_audit(
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  at      TEXT NOT NULL,
  kind    TEXT,
  actor   TEXT,
  subject TEXT,
  result  TEXT,
  detail  TEXT
);
CREATE INDEX IF NOT EXISTS idx_chain_audit_at ON chain_audit(at);

-- 区块链信息服务备案信息（单行配置）
CREATE TABLE IF NOT EXISTS chain_filing(
  id             INTEGER PRIMARY KEY CHECK (id = 1),
  service_name   TEXT,
  operator       TEXT,
  filing_no      TEXT,
  filing_date    TEXT,
  node_role      TEXT DEFAULT '全节点',
  region         TEXT DEFAULT '中华人民共和国境内',
  retention_days INTEGER DEFAULT 180,
  updated_at     TEXT
);

-- 门牌号站内邮件：正文留本地，链上只锚定摘要
CREATE TABLE IF NOT EXISTS mail_addr_msgs(
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  msgid       TEXT NOT NULL,
  from_addr   TEXT NOT NULL,
  to_addr     TEXT NOT NULL,
  cc          TEXT,
  subject     TEXT,
  body_text   TEXT,
  body_digest TEXT,
  att_json    TEXT,
  folder      TEXT DEFAULT 'inbox',
  owner_id    INTEGER DEFAULT 0,
  sent_at     TEXT,
  read_at     TEXT,
  starred     INTEGER DEFAULT 0,
  txid        TEXT,
  height      INTEGER,
  audit       TEXT,
  UNIQUE(msgid, owner_id, folder)
);
CREATE INDEX IF NOT EXISTS idx_mail_addr_owner ON mail_addr_msgs(owner_id, folder, sent_at);
CREATE INDEX IF NOT EXISTS idx_mail_addr_tx ON mail_addr_msgs(txid);
