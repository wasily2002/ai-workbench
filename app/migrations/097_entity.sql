-- R65：意识体（entity）与「见到就存在」的观测授权。
--
-- 设计要点（对应产品哲学）：
--   1. 存在是客观的：entities 里一行就代表"它存在"，任何人都可以问 /exists；
--   2. 描述需要交互：要拿到它的状态/能力，必须有一条 entity_links（数据交换已发生），
--      否则 observe 一律 not_observable —— 这等价于"别人没接触到你，就只能知道你存在"。
--   3. 每次建链/撤链都写进 ledger（事件哈希链），观察记录单独一张表留痕。

CREATE TABLE IF NOT EXISTS entities (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  did          TEXT NOT NULL UNIQUE,          -- did:wb:e:<24 hex>，由 owner+name 派生，可复算
  owner_did    TEXT NOT NULL,                 -- 谁拥有它
  tenant_id    INTEGER,
  name         TEXT NOT NULL,
  kind         TEXT NOT NULL DEFAULT 'object',-- person | vehicle | plant | animal | bot | object | place
  world_id     TEXT NOT NULL DEFAULT 'w_default',
  capabilities TEXT NOT NULL DEFAULT '[]',    -- JSON 数组：它能提供什么（api 名）
  visibility   TEXT NOT NULL DEFAULT 'link',  -- private | link | public
  state_json   TEXT,                          -- 它自己的状态（位置/朝向/血量/电量…）
  engine_url   TEXT,                          -- 它自己的引擎地址（每个意识体都是一个引擎）
  created_at   TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_entities_owner ON entities(owner_did, world_id);
CREATE INDEX IF NOT EXISTS ix_entities_world ON entities(world_id, kind);

CREATE TABLE IF NOT EXISTS entity_links (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  from_did   TEXT NOT NULL,                   -- 被观察方（授权人）
  to_did     TEXT NOT NULL,                   -- 观察方
  scope      TEXT NOT NULL DEFAULT '[]',      -- JSON：允许看哪些字段/能力，空=全部
  status     TEXT NOT NULL DEFAULT 'active',  -- active | revoked
  ledger_seq INTEGER,                         -- 写进 ledger 的事件序号（可审计）
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  revoked_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_entity_links_active
  ON entity_links(from_did, to_did) WHERE status='active';
CREATE INDEX IF NOT EXISTS ix_entity_links_to ON entity_links(to_did, status);

CREATE TABLE IF NOT EXISTS entity_observations (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  entity_did   TEXT NOT NULL,
  observer_did TEXT NOT NULL,
  link_id      INTEGER,
  ok           INTEGER NOT NULL,              -- 1 观察到 / 0 被拒
  reason       TEXT,                          -- not_linked | revoked | private | ok
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_entity_obs ON entity_observations(entity_did, created_at);
