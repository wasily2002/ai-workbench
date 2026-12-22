-- R64：真实支付接入层（充值订单 + 回调 + 对账）+ 钱包流水
-- 为什么要有 orders 和 ledger 两张表：
--   只改 chat_members.balance_cents 的话，钱是怎么来的、退给谁、对账差多少，事后一条都查不到。
--   支付是"钱"的事，必须有单号、有状态机、有流水、有幂等。

CREATE TABLE IF NOT EXISTS pay_orders (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  order_no     TEXT NOT NULL UNIQUE,             -- 我们自己生成的单号（回调幂等靠它）
  group_id     INTEGER,
  member_id    INTEGER,
  amount_cents INTEGER NOT NULL,                 -- 分，整数
  currency     TEXT NOT NULL DEFAULT 'CNY',
  provider     TEXT NOT NULL DEFAULT 'mock',     -- mock | wechat | alipay
  subject      TEXT,
  status       TEXT NOT NULL DEFAULT 'created',  -- created | paid | refunded | failed
  out_trade_no TEXT,                             -- 第三方流水号
  paid_at      TEXT,
  refunded_at  TEXT,
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_pay_orders ON pay_orders(status, id);

-- 每一次回调都留档，无论验签过没过。出问题时要能回答「那笔钱第三方说付了，我们为什么没入账」
CREATE TABLE IF NOT EXISTS pay_notifies (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  order_no   TEXT,
  provider   TEXT,
  body       TEXT,
  sig_ok     INTEGER NOT NULL DEFAULT 0,
  result     TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_pay_notifies ON pay_notifies(order_no, id);

-- 钱包流水：充值、发红包、抢到、退款、超时退回，每一分钱都要有来处和去处
CREATE TABLE IF NOT EXISTS wallet_ledger (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id      INTEGER,
  member_id     INTEGER NOT NULL,
  delta_cents   INTEGER NOT NULL,                -- 正=进账，负=出账
  balance_after INTEGER NOT NULL,
  reason        TEXT NOT NULL,                   -- topup | redpacket_send | redpacket_claim | redpacket_refund | pay_refund
  ref           TEXT,                            -- 订单号 / 红包 id
  created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_wallet_ledger ON wallet_ledger(member_id, id);
CREATE INDEX IF NOT EXISTS ix_wallet_ledger_ref ON wallet_ledger(ref);
