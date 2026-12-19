ALTER TABLE compliance_snapshots ADD COLUMN snapshot_json TEXT;
ALTER TABLE compliance_snapshots ADD COLUMN signature TEXT;
ALTER TABLE compliance_snapshots ADD COLUMN public_key TEXT;
ALTER TABLE effect_licenses ADD COLUMN license_token TEXT;
ALTER TABLE dataset_licenses ADD COLUMN license_token TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_effect_lic_order ON effect_licenses(order_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ds_lic_order ON dataset_licenses(order_id);
