-- R87：死信不能无限重生。
-- R86 的 revive 只看冷却时间：一条永久死边（对面域名都不在了）会每 REVIVE_AFTER 秒
-- 被复活一次、再失败一次，永久空转，还把 FANOUT 预算吃掉，挤占活边。
-- 这里给每条 job 记一个复活次数；超过上限直接判 dead（不再进 pending），
-- 需要人看一眼再用定向复位放出来。
ALTER TABLE push_jobs ADD COLUMN revive_count INTEGER DEFAULT 0;

-- 定向复位（ref = from_did:link_id）要走索引，否则一条一条扫全表
CREATE INDEX IF NOT EXISTS idx_push_jobs_ref ON push_jobs(ref, status);
