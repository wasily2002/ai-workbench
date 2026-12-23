-- R83：跨节点信任表（谁的公钥可以被我当"身份"来认）。
--
-- 为什么必须落库而不是每次调用传参：
--   R82 的 verify_chain(trust=...) 只能临时传，等于"每次验链都要有人手工递一张表"。
--   真实节点要长期记住对端公钥，且这张表本身要能审计（谁加的、什么时候、备注）。
--   注意：本表只存**公钥与信任关系**，不存任何私钥；不可信的公钥不进表。

CREATE TABLE IF NOT EXISTS node_trust (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  did        TEXT NOT NULL UNIQUE,            -- 对端节点 DID（did:wb:n:... 或 did:wb:...）
  jwk_json   TEXT NOT NULL,                   -- 对端公钥 JWK（JSON）
  label      TEXT NOT NULL DEFAULT '',        -- 人读备注：这台机器是谁
  added_by   TEXT NOT NULL DEFAULT '',        -- 谁加的（用户 DID / user:<id>）
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_node_trust_did ON node_trust(did);

-- 撤回要能被第三方查：给 entity_links 的撤销时间加索引，撤回清单按它排序
CREATE INDEX IF NOT EXISTS ix_entity_links_revoked ON entity_links(status, revoked_at);
