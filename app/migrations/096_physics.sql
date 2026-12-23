-- R65：米制确定性物理场景。
-- 为什么落库而不是放内存：这些场景是"世界"的一部分，服务重启后必须还在，
-- 而且 hash 要能作为"同一初始态跑出同一结果"的证据被别人复算。

CREATE TABLE IF NOT EXISTS physics_scenes (
  id          TEXT PRIMARY KEY,              -- scn_<12 hex>
  name        TEXT NOT NULL,
  planet      TEXT NOT NULL,                 -- earth | moon | mars | giant | blackhole
  dt          REAL NOT NULL DEFAULT 0.0166667,
  ticks       INTEGER NOT NULL DEFAULT 0,
  state_hash  TEXT,                          -- 当前状态的 sha256（确定性证据）
  bodies_json TEXT NOT NULL,                 -- 刚体清单
  weather_json TEXT,                         -- 风/雨/日照（可空=用行星默认）
  env_json    TEXT,                          -- 求解后的环境（g/空气密度/风/辐照度）
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_physics_scenes_planet ON physics_scenes(planet, updated_at);
