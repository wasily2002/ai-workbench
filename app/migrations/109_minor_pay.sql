-- R204：未成年人支付前置拦截
-- 1) 群成员挂到登录账号（没有这一列，支付链根本不知道"这是谁"）
-- 2) 订单留一份「当时是按哪一档放过的」快照（事后追责靠它，不能靠现在重算）
-- 3) 拦截留痕表

ALTER TABLE chat_members ADD COLUMN user_id INTEGER;
CREATE INDEX IF NOT EXISTS ix_chat_members_user ON chat_members(user_id);

ALTER TABLE pay_orders ADD COLUMN minor_tier TEXT;
ALTER TABLE pay_orders ADD COLUMN minor_check TEXT;
ALTER TABLE pay_orders ADD COLUMN guardian_consent_id INTEGER;

CREATE TABLE IF NOT EXISTS minor_pay_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  member_id INTEGER,
  user_id INTEGER,
  order_no TEXT NOT NULL DEFAULT '',
  cents INTEGER NOT NULL DEFAULT 0,
  result TEXT NOT NULL,            -- blocked / skipped（未校验放行）
  reason TEXT NOT NULL,            -- minor_under_8 / guardian_consent_required / per_order_limit / monthly_limit / unverified_member / minor_unverified
  tier TEXT,
  limit_cents INTEGER,
  month_used_cents INTEGER,
  detail_json TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_minor_attempts_user ON minor_pay_attempts(user_id);
CREATE INDEX IF NOT EXISTS ix_minor_attempts_time ON minor_pay_attempts(created_at);
