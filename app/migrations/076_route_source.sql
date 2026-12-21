-- R30：路由要能说清自己是哪来的。演示样本（source='demo'）不参与严格评测，
-- 否则基准集用自己的另一种说法给自己打分，命中率是假的。
ALTER TABLE learned_routes ADD COLUMN source TEXT NOT NULL DEFAULT 'run';
ALTER TABLE route_vectors ADD COLUMN source TEXT NOT NULL DEFAULT 'run';
