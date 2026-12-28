-- R203：分账对账差异自动建单 + 人工处理台
-- 对账记录本身已经在 030 里（settlement_reconciliations），这里只补「差异怎么处置」的字段。
ALTER TABLE settlement_reconciliations ADD COLUMN tolerance REAL;
ALTER TABLE settlement_reconciliations ADD COLUMN ticket_id INTEGER;
ALTER TABLE settlement_reconciliations ADD COLUMN operator_id INTEGER;
ALTER TABLE settlement_reconciliations ADD COLUMN resolution TEXT;
ALTER TABLE settlement_reconciliations ADD COLUMN resolution_note TEXT;
ALTER TABLE settlement_reconciliations ADD COLUMN resolved_at TEXT;
ALTER TABLE settlement_reconciliations ADD COLUMN updated_at TEXT;

-- 工单来源：'user'（人提交的问题）/ 'reconcile'（对账差异自动建）。
-- 差异单要能被处理台反查回批次，所以带 ref_type='settlement_recon' + ref_id。
ALTER TABLE tickets ADD COLUMN source TEXT DEFAULT 'user';
ALTER TABLE tickets ADD COLUMN ref_type TEXT;
ALTER TABLE tickets ADD COLUMN ref_id INTEGER;

CREATE INDEX IF NOT EXISTS idx_recon_batch ON settlement_reconciliations(batch_id);
CREATE INDEX IF NOT EXISTS idx_recon_status ON settlement_reconciliations(status);
CREATE INDEX IF NOT EXISTS idx_tickets_ref ON tickets(ref_type, ref_id);
