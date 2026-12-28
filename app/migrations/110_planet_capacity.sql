-- 110：星球容量预算（R205）
-- 只存「自己的星球」的外观与真实尺寸，以及外部容量源（云扩展包 / 联邦节点）。
CREATE TABLE IF NOT EXISTS planet_specs (
  world_id        TEXT PRIMARY KEY,
  radius_m        REAL NOT NULL,
  cell_m          REAL NOT NULL,
  bytes_per_cell  INTEGER NOT NULL DEFAULT 64,
  appearance_json TEXT NOT NULL DEFAULT '{}',
  version         INTEGER NOT NULL DEFAULT 1,
  updated_by      TEXT,
  updated_at      TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS planet_capacity_sources (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  kind           TEXT NOT NULL,              -- node（联邦节点） | cloud（云扩展包）
  name           TEXT,
  node_id        TEXT,
  endpoint       TEXT,
  storage_bytes  REAL NOT NULL DEFAULT 0,
  cells_per_sec  REAL NOT NULL DEFAULT 0,
  uplink_mbps    REAL NOT NULL DEFAULT 0,
  availability   REAL NOT NULL DEFAULT 0.6,
  verified       INTEGER NOT NULL DEFAULT 0,
  pack           TEXT,
  price_cents    INTEGER NOT NULL DEFAULT 0,
  expires_at     TEXT,
  added_by       TEXT,
  created_at     TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_planet_sources_kind ON planet_capacity_sources(kind);

CREATE TABLE IF NOT EXISTS planet_capacity_snapshots (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  taken_at   TEXT DEFAULT (datetime('now')),
  local_json TEXT NOT NULL,
  total_json TEXT NOT NULL
);
