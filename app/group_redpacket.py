"""群红包（R58）。

微信群里最有辨识度的那件东西。它不是「发一张卡片」，而是**一笔要被记清的账**：

- 钱用「分」存整数（浮点存钱迟早差一分）；
- 每个人一个钱包（`chat_members.balance_cents`），发红包先扣、抢到再进账；
- 拼手气用「二倍均值法」，最后一个拿走剩下的（和微信一致的手感，不会出现前几个人全包）；
- 24 小时没抢完，剩下的**退回发起人**（懒结算：下次有人打开/抢的时候再退，不靠定时任务）；
- 发起人不能抢自己的（微信也是这么定的，否则就是自己给自己刷）。

红包是一条 `kind='redpacket'` 的群消息，`media_json` 里只放 `rp_id`，
其余状态永远回表查——这样别人抢了之后，所有人的卡片都是最新的，不用在消息里复制账本。
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from app.db import get_conn
from app.group_chat import GroupError, _insert_msg

START_CENTS = 10000       # 新成员默认 100 元（演示用，真接了支付这里就是充值后的余额）
MAX_TOTAL_CENTS = 20000   # 单个红包最多 200 元，和微信一致
MAX_COUNT = 100
EXPIRE_HOURS = 24


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _me(conn, gid: int, member_id: int | None):
    """没指定成员就用群里的第一个人类（页面只有一个「我」）。"""
    if member_id is None:
        row = conn.execute("SELECT id FROM chat_members WHERE group_id=? AND kind='human'"
                           " ORDER BY id LIMIT 1", (gid,)).fetchone()
        member_id = row["id"] if row else None
    if not member_id:
        raise GroupError("member_not_found")
    m = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=?", (member_id, gid)).fetchone()
    if not m:
        raise GroupError("member_not_found")
    return m


def _state(conn, rp, member_id: int | None = None) -> dict:
    claims = conn.execute(
        "SELECT c.member_id, c.cents, c.created_at, m.name FROM group_redpacket_claims c"
        " LEFT JOIN chat_members m ON m.id=c.member_id WHERE c.rp_id=? ORDER BY c.id",
        (rp["id"],)).fetchall()
    mine = None
    if member_id:
        mine = next((c["cents"] for c in claims if int(c["member_id"]) == int(member_id)), None)
    sender = None
    if rp["sender_mid"]:
        sender = conn.execute("SELECT name FROM chat_members WHERE id=?", (rp["sender_mid"],)).fetchone()
    return {
        "rp_id": rp["id"], "group_id": rp["group_id"], "sender_mid": rp["sender_mid"],
        "sender": (sender["name"] if sender else ""),
        "total_cents": rp["total_cents"], "count": rp["count"],
        "remain_cents": rp["remain_cents"], "remain_count": rp["remain_count"],
        "kind": rp["kind"], "blessing": rp["blessing"] or "",
        "created_at": rp["created_at"], "expires_at": rp["expires_at"],
        "refunded": bool(rp["refunded_at"]),
        "empty": int(rp["remain_count"] or 0) <= 0 or bool(rp["refunded_at"]),
        "mine_cents": mine,
        "claims": [{"member_id": c["member_id"], "name": c["name"] or "有人",
                    "cents": c["cents"], "created_at": c["created_at"]} for c in claims],
    }


def _ledger_after(conn, member_id: int, gid: int | None, delta: int, reason: str, ref: str = "") -> int:
    """R64：钱已经改过之后调用，把「这次动了多少、动完剩多少」记一行流水。

    余额真值永远在 chat_members；流水只为事后核对（对账、纠纷、演示时被问"钱从哪来"）。
    """
    row = conn.execute("SELECT balance_cents FROM chat_members WHERE id=?", (member_id,)).fetchone()
    after = int((row["balance_cents"] if row else 0) or 0)
    conn.execute("INSERT INTO wallet_ledger(group_id, member_id, delta_cents, balance_after, reason,"
                 " ref, created_at) VALUES (?,?,?,?,?,?,?)",
                 (gid, member_id, delta, after, reason, ref, _now()))
    return after


def _refund(conn, rp) -> int:
    """超时没抢完：剩下的退回发起人。已经退过就不再退（幂等）。"""
    if rp["refunded_at"] or int(rp["remain_cents"] or 0) <= 0:
        return 0
    cents = int(rp["remain_cents"] or 0)
    if rp["sender_mid"]:
        conn.execute("UPDATE chat_members SET balance_cents=balance_cents+? WHERE id=?",
                     (cents, rp["sender_mid"]))
        _ledger_after(conn, int(rp["sender_mid"]), rp["group_id"], cents, "redpacket_refund", f"rp:{rp['id']}")
    conn.execute("UPDATE group_redpackets SET remain_cents=0, refunded_at=? WHERE id=?",
                 (_now(), rp["id"]))
    return cents


def _expired(rp) -> bool:
    try:
        return bool(rp["expires_at"]) and _now() > rp["expires_at"]
    except Exception:
        return False


def send(gid: int, member_id: int | None = None, total_cents: int = 0, count: int = 1,
         kind: str = "random", blessing: str = "") -> dict:
    """发红包：先扣钱、再落一条群消息，卡片里只带 rp_id。"""
    try:
        total_cents = int(total_cents or 0)
        count = int(count or 1)
    except Exception:
        raise GroupError("amount_required")
    if total_cents < 1:
        raise GroupError("amount_required")
    if total_cents > MAX_TOTAL_CENTS:
        raise GroupError("amount_too_large")
    if count < 1 or count > MAX_COUNT:
        raise GroupError("count_out_of_range")
    if total_cents < count:                      # 每份至少 1 分
        raise GroupError("amount_too_small")
    kind = "equal" if kind == "equal" else "random"
    blessing = (blessing or "").strip()[:40] or "恭喜发财，大吉大利"

    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise GroupError("group_not_found")
        me = _me(conn, gid, member_id)
        bal = int(me["balance_cents"] or 0)
        if bal < total_cents:
            raise GroupError("balance_low")
        conn.execute("UPDATE chat_members SET balance_cents=balance_cents-? WHERE id=?", (total_cents, me["id"]))
        expires = (datetime.now(timezone.utc) + timedelta(hours=EXPIRE_HOURS)).isoformat(timespec="seconds")
        rpid = conn.execute(
            "INSERT INTO group_redpackets(group_id, sender_mid, total_cents, count, remain_cents,"
            " remain_count, kind, blessing, created_at, expires_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (gid, me["id"], total_cents, count, total_cents, count, kind, blessing, _now(), expires)).lastrowid
        _ledger_after(conn, int(me["id"]), gid, -total_cents, "redpacket_send", f"rp:{rpid}")
        conn.commit()
        media = {"rp_id": rpid, "total_cents": total_cents, "count": count, "kind": kind,
                 "blessing": blessing, "sender": me["name"], "sender_mid": me["id"],
                 "remain_count": count, "remain_cents": total_cents, "expires_at": expires}
        gmid = _insert_msg(conn, gid, me["id"], "human", f"[红包] {blessing}", "redpacket", media)
        balance = bal - total_cents

    _pub(gid, rpid)
    return {"ok": True, "rp_id": rpid, "message_id": gmid, "media": media, "balance_cents": balance}


def _draw(remain_cents: int, remain_count: int) -> int:
    """拼手气：二倍均值法（1 分 ~ 剩余均值×2），并保证后面每人至少 1 分。"""
    if remain_count <= 1:
        return remain_cents
    avg = remain_cents / remain_count
    hi = max(1, min(int(avg * 2) - 1, remain_cents - (remain_count - 1)))
    return random.randint(1, hi)


def claim(gid: int, rp_id: int, member_id: int | None = None) -> dict:
    """抢红包：同一人只能抢一次；抢空了/过期了给明确的话，不假装成功。"""
    with get_conn() as conn:
        rp = conn.execute("SELECT * FROM group_redpackets WHERE id=? AND group_id=?",
                          (rp_id, gid)).fetchone()
        if not rp:
            raise GroupError("redpacket_not_found")
        me = _me(conn, gid, member_id)
        if rp["sender_mid"] and int(rp["sender_mid"]) == int(me["id"]):
            raise GroupError("cannot_grab_own")
        got = conn.execute("SELECT cents FROM group_redpacket_claims WHERE rp_id=? AND member_id=?",
                           (rp_id, me["id"])).fetchone()
        if got:
            st = _state(conn, rp, me["id"])
            return {"ok": True, "already": True, "cents": got["cents"], "state": st}
        if _expired(rp):
            _refund(conn, rp)
            conn.commit()
            raise GroupError("redpacket_expired")
        if int(rp["remain_count"] or 0) <= 0:
            raise GroupError("redpacket_empty")
        cents = (_draw(int(rp["remain_cents"]), int(rp["remain_count"])) if rp["kind"] != "equal"
                 else _equal_share(int(rp["total_cents"]), int(rp["count"]), int(rp["remain_count"])))
        cents = max(1, min(cents, int(rp["remain_cents"]) - (int(rp["remain_count"]) - 1)))
        conn.execute("INSERT INTO group_redpacket_claims(rp_id, member_id, cents, created_at)"
                     " VALUES (?,?,?,?)", (rp_id, me["id"], cents, _now()))
        conn.execute("UPDATE group_redpackets SET remain_cents=remain_cents-?,"
                     " remain_count=remain_count-1 WHERE id=?", (cents, rp_id))
        conn.execute("UPDATE chat_members SET balance_cents=balance_cents+? WHERE id=?", (cents, me["id"]))
        _ledger_after(conn, int(me["id"]), gid, cents, "redpacket_claim", f"rp:{rp_id}")
        conn.commit()
        rp = conn.execute("SELECT * FROM group_redpackets WHERE id=?", (rp_id,)).fetchone()
        st = _state(conn, rp, me["id"])
        bal = conn.execute("SELECT balance_cents FROM chat_members WHERE id=?", (me["id"],)).fetchone()["balance_cents"]
    _pub(gid, rp_id)
    return {"ok": True, "cents": cents, "state": st, "balance_cents": bal}


def _equal_share(total: int, count: int, remain_count: int) -> int:
    """均分：前几份多 1 分（余数），最后一份拿剩下的。"""
    base = total // count
    extra = total % count
    taken = count - remain_count                 # 已经领走的份数
    return base + (1 if taken < extra else 0)


def view(gid: int, rp_id: int, member_id: int | None = None) -> dict:
    """看红包详情；顺手把过期的钱退回去（不靠定时任务）。"""
    with get_conn() as conn:
        rp = conn.execute("SELECT * FROM group_redpackets WHERE id=? AND group_id=?",
                          (rp_id, gid)).fetchone()
        if not rp:
            raise GroupError("redpacket_not_found")
        if _expired(rp) and not rp["refunded_at"]:
            _refund(conn, rp)
            conn.commit()
            rp = conn.execute("SELECT * FROM group_redpackets WHERE id=?", (rp_id,)).fetchone()
        me = None
        try:
            me = _me(conn, gid, member_id)["id"]
        except GroupError:
            pass
        return _state(conn, rp, me)


def wallet(gid: int, member_id: int | None = None) -> dict:
    with get_conn() as conn:
        me = _me(conn, gid, member_id)
        sent = conn.execute("SELECT COALESCE(SUM(total_cents),0) AS s FROM group_redpackets"
                            " WHERE sender_mid=?", (me["id"],)).fetchone()["s"]
        got = conn.execute("SELECT COALESCE(SUM(cents),0) AS s FROM group_redpacket_claims"
                           " WHERE member_id=?", (me["id"],)).fetchone()["s"]
    return {"member_id": me["id"], "name": me["name"],
            "balance_cents": int(me["balance_cents"] or 0),
            "sent_cents": int(sent), "got_cents": int(got)}


def topup(gid: int, cents: int = 0, member_id: int | None = None, provider: str = "mock") -> dict:
    """充值：R64 起不再直接加钱，必须走「下单 → 回调 → 入账 → 流水」。

    沙箱（未配 PAY_NOTIFY_SECRET）下单后立刻模拟第三方付款，走的仍是同一条验签回调；
    接真网关时同一入口返回 `pay_url`，钱包要等回调到了才加钱。
    """
    from app import pay
    try:
        cents = int(cents or 0)
    except Exception:
        raise GroupError("amount_required")
    if cents <= 0:
        raise GroupError("amount_required")
    with get_conn() as conn:
        me = _me(conn, gid, member_id)
    try:
        order = pay.create_topup(gid, int(me["id"]), cents, provider)
    except pay.PayError as e:
        raise GroupError(e.code)
    paid = False
    if order.get("sandbox"):
        pay.mock_pay(order["order_no"])
        paid = True
    with get_conn() as conn:
        bal = conn.execute("SELECT balance_cents FROM chat_members WHERE id=?", (me["id"],)).fetchone()["balance_cents"]
    return {"ok": True, "balance_cents": int(bal), "order_no": order["order_no"],
            "paid": paid, "pay_url": order.get("pay_url"), "sandbox": order.get("sandbox")}


def _pub(gid: int, rp_id: int) -> None:
    """把最新状态推给所有打开这个群的人（卡片上的「还剩 n 个」实时变）。"""
    from app import group_bus
    try:
        st = view(gid, rp_id)
    except GroupError:
        return
    group_bus.publish(gid, {"type": "redpacket", "group_id": gid, "rp_id": rp_id, "state": st})
