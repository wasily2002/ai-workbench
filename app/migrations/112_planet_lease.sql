-- R207 联邦节点真租借校验：往对端真写分片、读回比对 sha256，通过才按 60% 计入
ALTER TABLE planet_capacity_sources ADD COLUMN lease_ok INTEGER NOT NULL DEFAULT 0;
ALTER TABLE planet_capacity_sources ADD COLUMN lease_at TEXT;
ALTER TABLE planet_capacity_sources ADD COLUMN lease_up_mbps REAL;
ALTER TABLE planet_capacity_sources ADD COLUMN lease_down_mbps REAL;
ALTER TABLE planet_capacity_sources ADD COLUMN leased_bytes REAL;
ALTER TABLE planet_capacity_sources ADD COLUMN lease_free_bytes REAL;
ALTER TABLE planet_capacity_sources ADD COLUMN lease_error TEXT;
