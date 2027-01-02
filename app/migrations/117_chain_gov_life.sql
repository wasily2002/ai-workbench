-- R233 治理提案的生命周期：会过期、可撤回、重复提案有明确规则。
-- ttl / expires_height 都写进提案交易与表里，任何节点只用链就能算出「这份提案到第几块作废」；
-- 撤回是第三类治理交易（gov_revoke），只允许提案人、只在 pending 时有效。
ALTER TABLE chain_gov_proposals ADD COLUMN ttl INTEGER;
ALTER TABLE chain_gov_proposals ADD COLUMN expires_height INTEGER;
ALTER TABLE chain_gov_proposals ADD COLUMN revoked_height INTEGER;
CREATE INDEX IF NOT EXISTS idx_gov_proposals_expire ON chain_gov_proposals(status, expires_height);
