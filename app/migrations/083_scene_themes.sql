-- R50：场景主题（地表「这套场景长什么样」）
-- 为什么需要一张表：用户要「贴一张网上的图 → 平台 AI 完善 → 变成我能走进去的场景」。
-- 主题必须跟着世界（world_id）走：同一颗星球，换个客户端进来看到的还是这套配色与雾。
CREATE TABLE IF NOT EXISTS scene_themes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  world_id TEXT,
  name TEXT NOT NULL,
  theme_json TEXT NOT NULL,
  -- 来源：preset 内置预设 / image 由一张图提取 / manual 手调 / ai AI 完善过
  source TEXT NOT NULL DEFAULT 'manual',
  image_file TEXT,              -- 参考图落盘文件名（~/.ai-workbench/scene_themes/）
  palette_json TEXT,            -- 从图里提取的配色（sky/horizon/ground/luma/sat/contrast）
  note TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_scene_themes_world_name ON scene_themes(world_id, name);
CREATE INDEX IF NOT EXISTS ix_scene_themes_world ON scene_themes(world_id);

-- 每个世界里「当前生效」的那一套
CREATE TABLE IF NOT EXISTS scene_theme_active (
  world_id TEXT PRIMARY KEY,
  theme_id INTEGER NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
