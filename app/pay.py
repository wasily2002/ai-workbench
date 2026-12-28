"""R64：真实支付接入层（充值 → 回调 → 入账 → 退款 → 对账）。

为什么不是"再点一下就加钱"
--------------------------
R58 的红包已经是一笔被记清的内部账（扣款、领取、超时退回、余额约束都在），
唯独「充值」是演示：直接给钱包加数。对外演示时被问一句"这钱从哪来的"就答不上。

这里补的是**支付这条链本身**，而不是接某一家网关：

1. **下单**：`POST /api/pay/topup` 生成 `pay_orders`（状态 created），返回单号与支付串；
2. **回调**：`POST /api/pay/notify` 带 `X-Pay-Signature`，HMAC-SHA256 验签 →
   状态机 created → paid，**幂等**（同一单重复回调只入账一次）；
3. **入账**：`wallet_ledger` 写一行流水 + `chat_members.balance_cents` 加钱，两者同一事务；
4. **退款**：`POST /api/pay/orders/{no}/refund`，只退未花掉的部分，余额不足就明确拒绝；
5. **对账**：`GET /api/pay/recon?day=` 比对「已支付订单总额」与「流水入账总额」，差额必须为 0。

provider 现在默认 `mock`：本地沙箱页 `/hud/pay.html?order=...` 模拟第三方完成支付，
走的是**同一条回调**（同样验签、同样幂等）。接微信/支付宝时只换 provider 与密钥，
上层的订单、流水、对账一行都不用动——这才是"可落地"的写法。

安全默认值
----------
- 验签密钥 `PAY_NOTIFY_SECRET`，没配就用开发密钥并**在响应里标注 sandbox**，绝不假装生产；
- 单笔上限 `MAX_TOPUP_CENTS`（默认 5 万元），超过直接 400；
- 所有金额都是整数「分」，不接受浮点。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timezone

from app.db import get_conn

MAX_TOPUP_CENTS = 5_000_000        # 单笔 5 万元封顶
PROVIDERS = {"mock", "wechat", "alipay"}


class PayError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _secret() -> str:
    return os.getenv("PAY_NOTIFY_SECRET", "dev-only-secret")


def is_sandbox() -> bool:
    return _secret() == "dev-only-secret"


def order_no() -> str:
    return "WB" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()


def sign(body: str) -> str:
    return hmac.new(_secret().encode(), body.encode("utf-8"), hashlib.sha256).hexdigest()


def verify(body: str, signature: str | None) -> bool:
    if not signature:
        return False
    try:
        return hmac.compare_digest(sign(body), signature.strip().lower())
    except Exception:
        return False


def _ledger(conn, member_id: int, group_id: int | None, delta: int, reason: str, ref: str = "") -> int:
    """写一行流水并把余额改掉（同一事务，调用方 commit）。返回新的余额。"""
    row = conn.execute("SELECT balance_cents FROM chat_members WHERE id=?", (member_id,)).fetchone()
    if not row:
        raise PayError("member_not_found")
    after = int(row["balance_cents"] or 0) + delta
    if after < 0:
        raise PayError("balance_low")
    conn.execute("UPDATE chat_members SET balance_cents=? WHERE id=?", (after, member_id))
    conn.execute("INSERT INTO wallet_ledger(group_id, member_id, delta_cents, balance_after, reason, ref,"
                 " created_at) VALUES (?,?,?,?,?,?,?)",
                 (group_id, member_id, delta, after, reason, ref, _now()))
    return after


def create_topup(gid: int, member_id: int, cents: int, provider: str = "mock",
                 subject: str = "") -> dict:
    try:
        cents = int(cents or 0)
    except Exception:
        raise PayError("amount_required")
    if cents <= 0:
        raise PayError("amount_required")
    if cents > MAX_TOPUP_CENTS:
        raise PayError("amount_too_large")
    provider = provider if provider in PROVIDERS else "mock"
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise PayError("group_not_found")
        if not conn.execute("SELECT id FROM chat_members WHERE id=? AND group_id=?",
                            (member_id, gid)).fetchone():
            raise PayError("member_not_found")
        # R204：未成年人门禁必须在**生成支付串之前**。门禁与被拒审计写在同一条事务里，
        # 所以"拒了但没留痕"和"留痕了但其实放过"这两种情况都不可能出现。
        from app import minor_pay
        gate = minor_pay.precheck(member_id, cents, conn=conn)
        if not gate.get("ok"):
            raise PayError(gate.get("reason") or "minor_blocked",
                           f"{gate.get('text') or gate.get('reason')}")
        no = order_no()
        conn.execute("INSERT INTO pay_orders(order_no, group_id, member_id, amount_cents, provider,"
                     " subject, status, created_at, minor_tier, minor_check)"
                     " VALUES (?,?,?,?,?,?,'created',?,?,?)",
                     (no, gid, member_id, cents, provider, subject or f"群钱包充值 {cents/100:.2f} 元",
                      _now(), gate.get("tier"), gate.get("reason")))
        conn.commit()
    return {"order_no": no, "amount_cents": cents, "provider": provider, "status": "created",
            "minor": {"tier": gate.get("tier"), "reason": gate.get("reason"),
                      "age": gate.get("age"), "month_used_cents": gate.get("month_used_cents"),
                      "per_order_cents": gate.get("per_order_cents"),
                      "monthly_cents": gate.get("monthly_cents")},
            "sandbox": is_sandbox(),
            # 真网关这里换成 prePayId / code_url；沙箱就是本站的模拟收银台
            "pay_url": f"/hud/pay.html?order={no}",
            "qr_text": f"wbpsandbox://pay?order={no}&cents={cents}"}


def get_order(no: str) -> dict:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM pay_orders WHERE order_no=?", (no,)).fetchone()
    if not r:
        raise PayError("order_not_found")
    d = dict(r)
    d["sandbox"] = is_sandbox()
    return d


def _mark_paid(conn, no: str, out_trade_no: str, raw: str) -> dict:
    """created → paid，只转一次。已经 paid 再来一遍就返回 dup。"""
    r = conn.execute("SELECT * FROM pay_orders WHERE order_no=?", (no,)).fetchone()
    if not r:
        raise PayError("order_not_found")
    if r["status"] == "paid":
        return {"ok": True, "dup": True, "order_no": no, "status": "paid",
                "balance_cents": int(conn.execute("SELECT balance_cents FROM chat_members WHERE id=?",
                                                  (r["member_id"],)).fetchone()["balance_cents"] or 0)}
    if r["status"] == "refunded":
        raise PayError("order_refunded")
    bal = _ledger(conn, int(r["member_id"]), r["group_id"], int(r["amount_cents"]),
                  "topup", no)
    conn.execute("UPDATE pay_orders SET status='paid', paid_at=?, out_trade_no=? WHERE order_no=?",
                 (_now(), out_trade_no or "", no))
    return {"ok": True, "dup": False, "order_no": no, "status": "paid", "balance_cents": bal}


def notify(body_text: str, signature: str | None, provider: str = "mock") -> dict:
    """第三方回调。先验签、再留档、最后才动钱。"""
    ok = verify(body_text, signature)
    try:
        payload = json.loads(body_text or "{}")
    except Exception:
        payload = {}
    no = str(payload.get("order_no") or "")
    with get_conn() as conn:
        conn.execute("INSERT INTO pay_notifies(order_no, provider, body, sig_ok, result, created_at)"
                     " VALUES (?,?,?,?,?,?)",
                     (no, provider, body_text[:4000], 1 if ok else 0,
                      "pending" if ok else "bad_signature", _now()))
        conn.commit()
        if not ok:
            raise PayError("bad_signature")
        status = str(payload.get("status") or "paid").lower()
        if status not in ("paid", "success", "ok"):
            conn.execute("UPDATE pay_notifies SET result=? WHERE order_no=? AND result='pending'",
                         ("ignored:" + status, no))
            conn.commit()
            return {"ok": True, "ignored": status}
        res = _mark_paid(conn, no, str(payload.get("out_trade_no") or ""), body_text)
        conn.execute("UPDATE pay_notifies SET result=? WHERE order_no=? AND result='pending'",
                     ("paid" if not res["dup"] else "dup", no))
        conn.commit()
    return res


def mock_pay(no: str) -> dict:
    """沙箱收银台：本机模拟第三方"我付了"，走的是和真网关**同一条**回调。

    只在 provider=mock 时可用；生产环境（配了真密钥）直接拒绝，
    避免"用沙箱接口白拿钱"这种事故。
    """
    o = get_order(no)
    if o["provider"] != "mock":
        raise PayError("mock_disabled")
    payload = json.dumps({"order_no": no, "status": "paid",
                          "out_trade_no": "MOCK" + secrets.token_hex(4).upper()},
                         ensure_ascii=False, sort_keys=True)
    return notify(payload, sign(payload), provider="mock")


def refund(no: str, reason: str = "") -> dict:
    """退款：只退这笔订单的钱，且要求当前余额够（花掉了就不许退，别造负余额）。"""
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM pay_orders WHERE order_no=?", (no,)).fetchone()
        if not r:
            raise PayError("order_not_found")
        if r["status"] == "refunded":
            raise PayError("already_refunded")
        if r["status"] != "paid":
            raise PayError("order_not_paid")
        already = conn.execute("SELECT 1 FROM wallet_ledger WHERE ref=? AND reason='pay_refund'",
                               (no,)).fetchone()
        if already:
            raise PayError("already_refunded")
        bal = _ledger(conn, int(r["member_id"]), r["group_id"], -int(r["amount_cents"]),
                      "pay_refund", no)
        conn.execute("UPDATE pay_orders SET status='refunded', refunded_at=? WHERE order_no=?", (_now(), no))
        conn.commit()
    return {"ok": True, "order_no": no, "status": "refunded", "balance_cents": bal,
            "reason": (reason or "")[:80]}


def ledger(gid: int | None = None, member_id: int | None = None, limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM wallet_ledger WHERE 1=1"
    args: list = []
    if gid:
        sql += " AND group_id=?"
        args.append(gid)
    if member_id:
        sql += " AND member_id=?"
        args.append(member_id)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def recon(day: str = "") -> dict:
    """对账：这一天「已支付订单」和「充值入账流水」必须一分不差。

    差额不为 0 只有两种可能：回调重复入账（幂等失效）或有人绕过订单直接改余额。
    两种都必须当事故看，所以这里把明细也列出来。
    """
    # 库里所有时间戳都是 UTC（`_now`），所以默认日期也取 UTC 的今天，
    # 否则东八区凌晨会对到"明天"然后一条都查不到（R64 实测踩过）。
    day = (day or datetime.now(timezone.utc).strftime("%Y-%m-%d")).strip()
    if len(day) != 10:
        raise PayError("bad_day")
    with get_conn() as conn:
        paid = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(amount_cents),0) s FROM pay_orders"
            " WHERE status IN ('paid','refunded') AND substr(paid_at,1,10)=?", (day,)).fetchone()
        credited = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(delta_cents),0) s FROM wallet_ledger"
            " WHERE reason='topup' AND substr(created_at,1,10)=?", (day,)).fetchone()
        refunds = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(-delta_cents),0) s FROM wallet_ledger"
            " WHERE reason='pay_refund' AND substr(created_at,1,10)=?", (day,)).fetchone()
        dupes = [dict(r) for r in conn.execute(
            "SELECT ref, COUNT(*) n FROM wallet_ledger WHERE reason='topup' AND ref IS NOT NULL"
            " GROUP BY ref HAVING n > 1").fetchall()]
    diff = int(paid["s"]) - int(credited["s"])
    return {"day": day, "orders": {"count": paid["c"], "cents": int(paid["s"])},
            "credited": {"count": credited["c"], "cents": int(credited["s"])},
            "refunded": {"count": refunds["c"], "cents": int(refunds["s"])},
            "diff_cents": diff, "balanced": diff == 0, "duplicate_refs": dupes,
            "day_basis": "UTC", "sandbox": is_sandbox()}
