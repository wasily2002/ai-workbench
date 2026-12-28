"""R204：未成年人支付前置拦截 —— 挂在**下单那一刻**的门禁，不是事后审计。

为什么放在 `pay.create_topup` 里面
--------------------------------
`app/minor.py`（P1-6）早就有 `can_trade()`：判定未成年、有无监护人同意。
问题是它**没人调**——支付链从 `create_topup` 直接进第三方，回头只在报表里
看见"某未成年人这个月充了 3800"。拦截必须发生在**订单生成之前**：
一旦返回了支付串，用户就已经在第三方收银台上，再拦就是退款纠纷。

三个必须先定死的东西
--------------------
1. **钱怎么算**：全部整数「分」。档位限额从环境变量 `WB_MINOR_LIMITS` 读
   （`"单笔8-16,月8-16,单笔16-18,月16-18"`，单位分），默认
   `5000,20000,10000,40000`。这套数额取自**游戏防沉迷的付费限额口径**，
   电商/工具类平台没有统一强制标准，所以它只是"保守默认值"，可由法务/运营覆盖——
   写死在代码里才是错的。
2. **月度累计口径**：按**账号（users.id）** 汇总，不是按群成员——同一个人
   在两个群里的钱包各充一遍，总额度还是一个人的。月份按 **UTC**（与 `pay._now()`
   同基线，否则东八区 1 号凌晨会对到上个月）。
   **退款不回冲额度**：否则「充 200 → 退 200 → 再充 200」可以无限循环刷额度。
3. **未绑定账号的成员**：群聊里的 AI 成员和游客成员没有 `users.id`。
   默认放行并记一条 `unverified_member` 审计（记清楚"这笔没做年龄校验"），
   设 `WB_MINOR_STRICT=1` 则直接拒（`minor_unverified`）——由部署方选，
   不替用户决定。

拦截结果落 `minor_pay_attempts`：只记**被拒**和**未校验**，成功的不记
（`pay_orders` 已经有这笔单，重复记会把表撑成流水账）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from app.db import get_conn
from app.minor import age_of, guardian_verified

MINOR_AGE = 18
# (下限, 上限, 单笔上限分, 月度上限分)
DEFAULT_TIERS = (
    (0, 8, 0, 0),          # < 8 周岁：不提供付费服务
    (8, 16, 5_000, 20_000),    # 8–16 周岁：单笔 50 元，月累计 200 元
    (16, 18, 10_000, 40_000),  # 16–18 周岁：单笔 100 元，月累计 400 元
)

REASON_TEXT = {
    "ok": "通过",
    "unverified_member": "该成员未绑定账号，未做年龄校验",
    "minor_unverified": "该成员未绑定账号，严格模式下拒绝支付",
    "minor_under_8": "不满 8 周岁不提供付费服务",
    "guardian_consent_required": "未成年人需监护人同意后才能支付",
    "per_order_limit": "超过单笔限额",
    "monthly_limit": "超过本月累计限额",
}


def strict() -> bool:
    return (os.getenv("WB_MINOR_STRICT", "false") or "").strip().lower() in ("1", "true", "yes", "on")


def tiers() -> tuple:
    raw = (os.getenv("WB_MINOR_LIMITS") or "").strip()
    if not raw:
        return DEFAULT_TIERS
    try:
        nums = [int(x) for x in raw.split(",") if x.strip()]
        if len(nums) != 4:
            return DEFAULT_TIERS
        return ((0, 8, 0, 0), (8, 16, nums[0], nums[1]), (16, 18, nums[2], nums[3]))
    except Exception:
        return DEFAULT_TIERS


def tier_of(age: int | None) -> dict:
    """>= 18 或年龄未知都返回成年档（per_order=None 表示不限额）。"""
    if age is None or age >= MINOR_AGE:
        return {"key": "adult", "per_order_cents": None, "monthly_cents": None,
                "label": "成年 / 未声明年龄"}
    for lo, hi, per, monthly in tiers():
        if lo <= age < hi:
            return {"key": f"{lo}_{hi}", "per_order_cents": per, "monthly_cents": monthly,
                    "label": f"{lo}–{hi} 周岁"}
    return {"key": "adult", "per_order_cents": None, "monthly_cents": None, "label": "成年"}


def _month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def month_used_cents(user_id: int, conn=None) -> int:
    """该账号本月已支付（含已退款，退款不回冲）的充值总额。"""
    own = conn is None
    c = conn or get_conn()
    try:
        row = c.execute(
            """SELECT COALESCE(SUM(o.amount_cents),0) s FROM pay_orders o
               JOIN chat_members m ON m.id = o.member_id
               WHERE m.user_id=? AND o.status IN ('paid','refunded')
                 AND substr(o.paid_at,1,7)=?""", (user_id, _month_key())).fetchone()
        return int(row["s"] or 0)
    finally:
        if own:
            c.close()


def record_attempt(conn, member_id, user_id, cents, result, reason, order_no="", info=None):
    info = info or {}
    conn.execute(
        """INSERT INTO minor_pay_attempts(member_id, user_id, order_no, cents, result, reason,
             tier, limit_cents, month_used_cents, detail_json, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (member_id, user_id, order_no or "", int(cents or 0), result, reason,
         info.get("tier"), info.get("limit_cents"), info.get("month_used_cents"),
         json.dumps(info, ensure_ascii=False), _now()))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def precheck(member_id: int, cents: int, conn=None, order_no: str = "") -> dict:
    """支付前门禁。返回 `{ok, reason, tier, ...}`，**不抛异常**——异常留给调用方决定 HTTP 语义。

    调用方可以把 `conn` 传进来，让"校验-落审计-插订单"在同一个事务里。
    """
    own = conn is None
    c = conn or get_conn()
    try:
        m = c.execute("SELECT id, user_id FROM chat_members WHERE id=?", (member_id,)).fetchone()
        if not m:
            return {"ok": False, "reason": "member_not_found", "tier": None}
        user_id = m["user_id"]
        if not user_id:
            reason = "minor_unverified" if strict() else "unverified_member"
            info = {"tier": None, "limit_cents": None, "month_used_cents": None}
            record_attempt(c, member_id, None, cents, "blocked" if strict() else "skipped",
                           reason, order_no, info)
            c.commit()
            return {"ok": not strict(), "reason": reason, "tier": None,
                    "per_order_cents": None, "monthly_cents": None,
                    "month_used_cents": 0, "guardian_consent": False, "user_id": None,
                    "text": REASON_TEXT.get(reason, reason)}

        u = c.execute("SELECT id, birthdate, is_minor FROM users WHERE id=?", (user_id,)).fetchone()
        if not u:
            return {"ok": False, "reason": "user_not_found", "tier": None}
        age = age_of(u["birthdate"])
        is_minor = bool(u["is_minor"]) or (age is not None and age < MINOR_AGE)
        t = tier_of(age)
        base = {"user_id": user_id, "age": age, "tier": t["key"],
                "per_order_cents": t["per_order_cents"], "monthly_cents": t["monthly_cents"],
                "guardian_consent": False, "month_used_cents": 0}

        if not is_minor:
            return {**base, "ok": True, "reason": "ok", "text": REASON_TEXT["ok"]}

        consent = guardian_verified(user_id)
        used = month_used_cents(user_id, conn=c)
        base.update({"guardian_consent": consent, "month_used_cents": used})

        if not consent:
            reason = "guardian_consent_required"
        elif t["per_order_cents"] == 0:
            reason = "minor_under_8"
        elif t["per_order_cents"] is not None and int(cents or 0) > t["per_order_cents"]:
            reason = "per_order_limit"
        elif t["monthly_cents"] is not None and used + int(cents or 0) > t["monthly_cents"]:
            reason = "monthly_limit"
        else:
            return {**base, "ok": True, "reason": "ok", "text": REASON_TEXT["ok"]}

        info = {"tier": t["key"], "limit_cents": t["per_order_cents"],
                "monthly_cents": t["monthly_cents"], "month_used_cents": used,
                "age": age, "guardian_consent": consent}
        record_attempt(c, member_id, user_id, cents, "blocked", reason, order_no, info)
        c.commit()
        return {**base, "ok": False, "reason": reason, "text": REASON_TEXT.get(reason, reason)}
    finally:
        if own:
            c.close()


def bind_member(member_id: int, user_id: int) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_members WHERE id=?", (member_id,)).fetchone():
            raise ValueError("member_not_found")
        if not conn.execute("SELECT id FROM users WHERE id=?", (user_id,)).fetchone():
            raise ValueError("user_not_found")
        conn.execute("UPDATE chat_members SET user_id=? WHERE id=?", (user_id, member_id))
        conn.commit()
    return {"member_id": member_id, "user_id": user_id}


def status(user_id: int) -> dict:
    """一个账号的守护现状：年龄、档位、已用额度、是否可付、最近拦截。"""
    with get_conn() as conn:
        u = conn.execute("SELECT id, username, birthdate, is_minor, guardian_consent_at"
                         " FROM users WHERE id=?", (user_id,)).fetchone()
        if not u:
            raise ValueError("user_not_found")
        age = age_of(u["birthdate"])
        is_minor = bool(u["is_minor"]) or (age is not None and age < MINOR_AGE)
        t = tier_of(age)
        consent = guardian_verified(user_id)
        used = month_used_cents(user_id, conn=conn)
        members = [dict(r) for r in conn.execute(
            "SELECT id, group_id, name, kind FROM chat_members WHERE user_id=?", (user_id,)).fetchall()]
        unbound = int(conn.execute(
            "SELECT COUNT(*) c FROM chat_members WHERE user_id IS NULL AND kind='human'").fetchone()["c"])
        attempts = [dict(r) for r in conn.execute(
            "SELECT * FROM minor_pay_attempts WHERE user_id=? ORDER BY id DESC LIMIT 8", (user_id,)).fetchall()]
    remaining = None
    if t["monthly_cents"] is not None:
        remaining = max(0, t["monthly_cents"] - used)
    return {"user_id": user_id, "username": u["username"], "birthdate": u["birthdate"],
            "age": age, "is_minor": is_minor, "tier": t["key"], "tier_label": t["label"],
            "per_order_cents": t["per_order_cents"], "monthly_cents": t["monthly_cents"],
            "month_used_cents": used, "month_remaining_cents": remaining,
            "guardian_consent": consent, "guardian_consent_at": u["guardian_consent_at"],
            "members": members, "unbound_human_members": unbound,
            "attempts": attempts, "strict": strict(), "month": _month_key()}


def attempts(limit: int = 20, user_id: int | None = None) -> list[dict]:
    sql = "SELECT * FROM minor_pay_attempts WHERE 1=1"
    args: list = []
    if user_id:
        sql += " AND user_id=?"
        args.append(int(user_id))
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
