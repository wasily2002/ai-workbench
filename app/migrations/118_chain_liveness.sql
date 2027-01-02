-- R234 出块活跃度与轮次接管：
-- 第 h 块本该谁出（按当时的验证者名单轮转）记在块上，接管出块时 proposer≠expected_proposer，
-- 这就是「某人缺席」的链上证据——各节点重放同一份链得到同一份统计，不看本地心跳。
-- 两列都不进块头哈希（_block_header 未改动），老块为 NULL 视为无缺席，向后兼容。
ALTER TABLE chain_blocks ADD COLUMN expected_proposer TEXT;
ALTER TABLE chain_blocks ADD COLUMN override_reason TEXT;
