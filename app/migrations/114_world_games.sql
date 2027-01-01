-- R227：世界里的「游戏系统」
-- 用户口径：这个系统本身不实现战争功能；想玩带对抗的玩法，就在自己的世界里建游戏。
-- 所以游戏是**世界的附属物**：每条记录挂 world_id，只有建它的人能改/删，
-- 别人的世界看不到你的游戏列表（除非世界本身公开）。
CREATE TABLE IF NOT EXISTS world_games (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  gid         TEXT UNIQUE NOT NULL,          -- 短 id（链接/前端用），如 g_3f9a1c
  world_id    TEXT NOT NULL,                 -- 挂在哪个世界
  owner_id    INTEGER NOT NULL,              -- 建它的人
  name        TEXT NOT NULL,
  kind        TEXT NOT NULL,                 -- 模板：collect（星尘收集）
  config_json TEXT DEFAULT '{}',
  plays       INTEGER DEFAULT 0,
  best_score  INTEGER DEFAULT 0,
  created_at  TEXT DEFAULT (datetime('now')),
  updated_at  TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_world_games_world ON world_games(world_id);

CREATE TABLE IF NOT EXISTS world_game_runs (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  gid         TEXT NOT NULL,
  user_id     INTEGER NOT NULL,
  score       INTEGER DEFAULT 0,
  duration_ms INTEGER DEFAULT 0,
  detail_json TEXT DEFAULT '{}',
  created_at  TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_world_game_runs_gid ON world_game_runs(gid, score DESC);
