-- 062_plugins_v5.sql
-- v5.0 P1 对齐：世界 tick 状态表（060 名被 ship_state 占用，插件迁移统一放在 061/062）

CREATE TABLE IF NOT EXISTS world_tick_state (
    world_id TEXT PRIMARY KEY,
    tick_seconds INTEGER DEFAULT 60,
    last_tick_at TEXT,
    tick_count INTEGER DEFAULT 0
);

-- 数据迁移：P1 早期 id（sim_clock/view_fps）→ v5.0 命名空间（sim.clock/view.fps）
DELETE FROM plugin_installs WHERE plugin_id IN ('sim_clock','view_fps');
UPDATE OR IGNORE plugin_permissions SET plugin_id='sim.clock' WHERE plugin_id='sim_clock';
UPDATE OR IGNORE plugin_permissions SET plugin_id='view.fps'  WHERE plugin_id='view_fps';
UPDATE plugin_events SET plugin_id='sim.clock' WHERE plugin_id='sim_clock';
UPDATE plugin_events SET plugin_id='view.fps'  WHERE plugin_id='view_fps';
DELETE FROM plugins WHERE plugin_id IN ('sim_clock','view_fps');
