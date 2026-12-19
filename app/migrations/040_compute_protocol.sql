ALTER TABLE compute_tasks ADD COLUMN payload_json TEXT;
ALTER TABLE compute_tasks ADD COLUMN result_json TEXT;
ALTER TABLE compute_tasks ADD COLUMN retry_count INTEGER DEFAULT 0;
ALTER TABLE compute_tasks ADD COLUMN last_error TEXT;
ALTER TABLE compute_providers ADD COLUMN max_concurrency INTEGER DEFAULT 1;
ALTER TABLE compute_providers ADD COLUMN current_load INTEGER DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_ct_provider_status ON compute_tasks(provider_id, status);
