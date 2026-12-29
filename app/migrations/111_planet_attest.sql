-- 111：联邦节点真实握手（R206）
-- 节点容量不再靠手填：/api/planet/sources/{id}/verify 真向对端要签名证明，
-- 通过后 storage_bytes/cells_per_sec/uplink_mbps 换成**对端实测值**，
-- 并留下握手时延与失败原因，让「未验证 35%」有据可查。
ALTER TABLE planet_capacity_sources ADD COLUMN verified_at     TEXT;
ALTER TABLE planet_capacity_sources ADD COLUMN last_latency_ms REAL;
ALTER TABLE planet_capacity_sources ADD COLUMN last_error      TEXT;
ALTER TABLE planet_capacity_sources ADD COLUMN attested_json   TEXT;

CREATE INDEX IF NOT EXISTS ix_planet_sources_verified ON planet_capacity_sources(verified);
