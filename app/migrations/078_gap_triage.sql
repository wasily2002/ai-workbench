-- R33：缺口先分级。库里没有这句话时，"该问人"还是"该直接扩写"是两回事：
-- 归错了技能再扩写，等于拿模型的想象力给错数据扩量。分级结果落在缺口行上。
ALTER TABLE evolve_gaps ADD COLUMN triage TEXT NOT NULL DEFAULT 'tool';   -- tool | ask
ALTER TABLE evolve_gaps ADD COLUMN candidates_json TEXT;                  -- [{"tool","label","score"}]，给前端点选
ALTER TABLE evolve_gaps ADD COLUMN question TEXT;                         -- 要问用户的那句话
