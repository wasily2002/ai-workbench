-- R41：宏观（星图）→ 中观（室内）打通：室内场景带上地理锚点与来源楼
ALTER TABLE indoor_scenes ADD COLUMN lat REAL;
ALTER TABLE indoor_scenes ADD COLUMN lon REAL;
ALTER TABLE indoor_scenes ADD COLUMN world_id TEXT;
ALTER TABLE indoor_scenes ADD COLUMN building_key TEXT;
ALTER TABLE indoor_scenes ADD COLUMN building_label TEXT;
ALTER TABLE indoor_scenes ADD COLUMN building_kind TEXT;
ALTER TABLE indoor_scenes ADD COLUMN source TEXT;
ALTER TABLE indoor_scenes ADD COLUMN anchor_name TEXT;
CREATE INDEX IF NOT EXISTS ix_indoor_scenes_world ON indoor_scenes(world_id, building_key);
