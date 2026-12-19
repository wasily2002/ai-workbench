ALTER TABLE payments ADD COLUMN provider_trade_no TEXT;
ALTER TABLE payments ADD COLUMN raw_callback TEXT;
ALTER TABLE payments ADD COLUMN updated_at TEXT;
ALTER TABLE orders ADD COLUMN out_trade_no TEXT;
ALTER TABLE orders ADD COLUMN paid_at TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_order_trade ON payments(order_id, provider_trade_no);
CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_out_trade_no ON orders(out_trade_no);
