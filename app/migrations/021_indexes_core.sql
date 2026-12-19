CREATE INDEX IF NOT EXISTS idx_fv_file ON file_versions(file_id);
CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks(file_id);
CREATE INDEX IF NOT EXISTS idx_emb_chunk ON embeddings(chunk_id);
CREATE INDEX IF NOT EXISTS idx_hist_url ON history_entries(url);
CREATE INDEX IF NOT EXISTS idx_events_type ON events(type, created_at);
CREATE INDEX IF NOT EXISTS idx_outbox_status ON outbox(status, priority);
CREATE INDEX IF NOT EXISTS idx_oplog_token ON operation_log(undo_token);
