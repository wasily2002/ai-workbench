-- 098_system_world.sql
-- R65 自检补洞：意识体建链/撤链写的是 world_events，但默认世界 id `w_default`
-- 在 worlds 表里根本没有记录 —— 于是账本 API 报 404 world_not_found，
-- "建链可审计"这句话落不了地（审计链存在，但没人能按世界去校验）。
-- 这里把 `w_default` 补成一条真实、公开的系统世界：存在图（公共）。
-- 用 INSERT OR IGNORE，重复执行安全；已有同名记录时不动它。
INSERT OR IGNORE INTO worlds
  (world_id, name, tenant_id, visibility, entry, created_at, updated_at)
VALUES
  ('w_default', '存在图（公共）', 'default', 'public', 'hud/entity.html',
   datetime('now'), datetime('now'));
