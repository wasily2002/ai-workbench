-- 063: DID 身份（P6）
-- 目标：登录可完全脱离"用户名+密码"，改为本机密钥对签名；租户由 DID 派生。
-- 不改动既有 users / tenants 结构（向后兼容，密码登录继续可用）。

CREATE TABLE IF NOT EXISTS did_identities (
    did           TEXT PRIMARY KEY,          -- did:wb:<base64url(sha256(jwk))[:22]>
    public_key_jwk TEXT NOT NULL,            -- {"crv","kty","x","y"}（P-256）
    alg           TEXT NOT NULL DEFAULT 'ES256',
    user_id       INTEGER,                   -- 关联 users.id，首次登录时创建
    display_name  TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen_at  TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_did_identities_user ON did_identities(user_id);

CREATE TABLE IF NOT EXISTS did_challenges (
    nonce      TEXT PRIMARY KEY,
    did        TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at TEXT NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_did_challenges_did ON did_challenges(did);

-- 租户与 DID 的对应关系（便于按身份反查空间；id 本身即为 t_<sha256(did)[:8]>）
CREATE TABLE IF NOT EXISTS did_tenants (
    did       TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
