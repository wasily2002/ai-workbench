-- 060_ship_state.sql
-- 星图 3D 引擎存档：飞船位置/速度/能量/统计/任务，按 (世界, 用户) 唯一。
-- 只存"进度"，不存任何业务数据；用于刷新/换端后接着飞。

CREATE TABLE IF NOT EXISTS ship_state (
    world_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    x REAL DEFAULT 0,
    y REAL DEFAULT 0,
    z REAL DEFAULT 0,
    vx REAL DEFAULT 0,
    vy REAL DEFAULT 0,
    vz REAL DEFAULT 0,
    heading REAL DEFAULT 0,
    energy REAL DEFAULT 100,
    hull REAL DEFAULT 100,
    stats_json TEXT DEFAULT '{}',
    missions_json TEXT DEFAULT '[]',
    updated_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (world_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_ship_state_world ON ship_state(world_id);
