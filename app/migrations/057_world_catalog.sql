-- 057_world_catalog.sql
-- 阶段 C：公共宇宙目录 + star（C 语义的公共视图）
CREATE TABLE IF NOT EXISTS world_catalog (
    world_id TEXT PRIMARY KEY,
    name TEXT,
    description TEXT,
    forked_count INTEGER DEFAULT 0,
    star_count INTEGER DEFAULT 0,
    visibility TEXT DEFAULT 'public',
    publisher_id INTEGER,
    published_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS world_stars (
    world_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    starred_at TEXT DEFAULT (datetime('now')),
    UNIQUE(world_id, user_id)
);
