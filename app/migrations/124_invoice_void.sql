-- 124_invoice_void.sql
-- R257：中国口径的「发票作废」。红冲（red_flushed）是针对已交付/已认证的票，要开负数红字票并留红字确认单；
-- 作废（void）是当月开具、未交付/未认证、把全部联次收回时用 —— 作废后该号码不得复用，本机也不复用编号，
-- 只是把这张票从「有效票」里摘出来，票面留档。没有原因字段就无法在税务检查时说明为什么作废，故加两列。
ALTER TABLE invoices ADD COLUMN void_reason TEXT;
ALTER TABLE invoices ADD COLUMN voided_at TEXT;

CREATE INDEX IF NOT EXISTS idx_invoices_status ON invoices(jurisdiction, status, doc_type);
