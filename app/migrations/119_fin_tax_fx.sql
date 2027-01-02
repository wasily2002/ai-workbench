-- R247：财务中心（多币种 / 税额口径 / 发票号序列）
-- 为什么要把税额拆成最小单位整数：金额用 REAL 存，0.1+0.2 这种事在申报表上就是「差一分」，
-- 对账时会被当成差异单。这里新增 net_minor / tax_minor / gross_minor 三个整数列，
-- 老的 amount / tax（REAL）保留兼容旧前端，新逻辑一律走整数。

ALTER TABLE invoices ADD COLUMN jurisdiction TEXT DEFAULT 'CN';
ALTER TABLE invoices ADD COLUMN currency TEXT DEFAULT 'CNY';
ALTER TABLE invoices ADD COLUMN tax_rate REAL;
ALTER TABLE invoices ADD COLUMN net_minor INTEGER;
ALTER TABLE invoices ADD COLUMN tax_minor INTEGER;
ALTER TABLE invoices ADD COLUMN gross_minor INTEGER;
ALTER TABLE invoices ADD COLUMN seller_tax_id TEXT;
ALTER TABLE invoices ADD COLUMN buyer_name TEXT;
ALTER TABLE invoices ADD COLUMN buyer_tax_id TEXT;
ALTER TABLE invoices ADD COLUMN invoice_code TEXT;
ALTER TABLE invoices ADD COLUMN doc_type TEXT DEFAULT 'blue';
ALTER TABLE invoices ADD COLUMN reverse_charge INTEGER DEFAULT 0;
ALTER TABLE invoices ADD COLUMN fx_rate REAL;
ALTER TABLE invoices ADD COLUMN fx_as_of TEXT;
ALTER TABLE invoices ADD COLUMN base_currency TEXT DEFAULT 'CNY';
ALTER TABLE invoices ADD COLUMN base_amount_minor INTEGER;
ALTER TABLE invoices ADD COLUMN compliance_json TEXT;
ALTER TABLE invoices ADD COLUMN red_of INTEGER;

CREATE INDEX IF NOT EXISTS idx_invoices_order ON invoices(order_id, status);
CREATE INDEX IF NOT EXISTS idx_invoices_doc ON invoices(jurisdiction, doc_type, id);

-- 发票号序列：中国按「代码+号码」，国外按「连续序」，两者都靠这张表分配，绝不撞号
CREATE TABLE IF NOT EXISTS invoice_seq (
  scope      TEXT PRIMARY KEY,           -- cn_number | seq_INV
  last_value INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT DEFAULT (datetime('now'))
);

-- 汇率：一张单据只用开票日汇率，所以按 (base, quote, as_of) 唯一
CREATE TABLE IF NOT EXISTS fx_rates (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  base       TEXT NOT NULL,
  quote      TEXT NOT NULL,
  rate       REAL NOT NULL,
  as_of      TEXT NOT NULL,
  source     TEXT DEFAULT 'manual',
  created_at TEXT DEFAULT (datetime('now')),
  UNIQUE(base, quote, as_of)
);

CREATE INDEX IF NOT EXISTS idx_fx_lookup ON fx_rates(base, quote, as_of DESC);

-- 种子汇率：source 标 seed:<日期>，界面上会显示「演示汇率，请按业务日更新」。
-- 不种子的话第一次开门户报表就全是 fx_missing，反而掩盖真正要配的东西。
INSERT OR IGNORE INTO fx_rates(base, quote, rate, as_of, source) VALUES
  ('USD','CNY',7.1800,'2027-01-02','seed:2027-01-02'),
  ('EUR','CNY',7.7600,'2027-01-02','seed:2027-01-02'),
  ('HKD','CNY',0.9210,'2027-01-02','seed:2027-01-02'),
  ('GBP','CNY',9.0500,'2027-01-02','seed:2027-01-02'),
  ('JPY','CNY',0.0478,'2027-01-02','seed:2027-01-02'),
  ('AED','CNY',1.9550,'2027-01-02','seed:2027-01-02'),
  ('SAR','CNY',1.9140,'2027-01-02','seed:2027-01-02'),
  ('SGD','CNY',5.3400,'2027-01-02','seed:2027-01-02'),
  ('AUD','CNY',4.6900,'2027-01-02','seed:2027-01-02');
