# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
"""分账提交 + 对账 + 差异处置（R203）。

三条口径，先写清避免以后再猜：

1. **对账口径**：`diff = provider_total − internal_total`。
   正数=通道给的钱比我们记的多（多给），负数=通道少给。判定用**分币级容差**
   `TOLERANCE = 0.01`，`|diff| <= 容差` 才算平；不搞"看着差不多就算平"。
2. **差异建单**：`|diff|` 分三档 → urgent ≥ 1000 / high ≥ 100 / normal 其余。
   一个批次同一时刻只允许一张「未处置」的差异单：重复对账走复用，不刷单。
3. **处置动作**（人工处理台，四选一，不可回头）：
   - `accept_internal` 以我方账为准，通道侧差异记账外
   - `accept_provider` 以通道账为准，我方分账金额按通道改
   - `repost` 重推分账：把该批次的分账打回 pending，等下次提交重跑
   - `ignore` 挂账不处理（只留痕，不改任何金额）

处置只改状态与留痕，不直接改订单金额；`repost` 是唯一会动分账记录的动作，
所以接口层对 `repost` 额外要求 step-up（见 `app/settlement_api.py`）。
"""
import asyncio
import json
from datetime import datetime, timezone

from app import notify, tickets_sla
from app.db import get_conn

TOLERANCE = 0.01
DIFF_LEVELS = ((1000.0, "urgent"), (100.0, "high"), (0.0, "normal"))
RESOLUTIONS = ("accept_internal", "accept_provider", "repost", "ignore")
OPEN_RECON = ("pending", "diff")          # 还没处置的对账记录
DONE_RECON = ("matched", "resolved", "ignored")


# ---------------------------------------------------------------- 分账提交
def submit_split_for_order(order_id):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, account, amount, role FROM revenue_splits WHERE order_id=? AND settlement_status='pending'",
            (order_id,)).fetchall()
        if not rows:
            return {"status": "noop"}
        splits = [{"account": r["account"], "amount": str(r["amount"]), "role": r["role"]} for r in rows]
        batch_id = f"mock-batch-{order_id}"
        resp = {"batch_id": batch_id, "status": "submitted",
                "tx_ids": [f"mock-tx-{order_id}-{i}" for i in range(len(splits))],
                "internal_total": round(sum(float(r["amount"]) for r in rows), 2)}
        conn.execute(
            """INSERT INTO settlement_batches(provider, order_id, batch_id, status, request_json, response_json)
               VALUES ('mock', ?, ?, 'submitted', ?, ?)""",
            (order_id, batch_id, json.dumps(splits), json.dumps(resp)))
        for i, r in enumerate(rows):
            conn.execute(
                """UPDATE revenue_splits SET settlement_provider='mock', settlement_batch_id=?, settlement_tx_id=?,
                    settlement_status='submitted', settled_at=datetime('now') WHERE id=?""",
                (batch_id, resp["tx_ids"][i], r["id"]))
        conn.commit()
    return resp


# ---------------------------------------------------------------- 对账
def _internal_total(conn, batch_id):
    row = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM revenue_splits WHERE settlement_batch_id=?",
        (batch_id,)).fetchone()
    return round(float(row["total"]), 2)


def _batch(conn, batch_id):
    row = conn.execute("SELECT * FROM settlement_batches WHERE batch_id=? ORDER BY id DESC LIMIT 1",
                       (batch_id,)).fetchone()
    return dict(row) if row else None


def priority_for(diff):
    """差异幅度 → 工单优先级。按绝对值，不分正负（多给少给都严重）。"""
    mag = abs(float(diff))
    for threshold, prio in DIFF_LEVELS:
        if mag >= threshold:
            return prio
    return "normal"


def _open_diff_ticket(conn, recon_id, batch_id, order_id, internal_total, provider_total, diff):
    """为该差异开一张工单；已有未关闭的就复用（幂等）。

    幂等键取 **批次**，不是对账记录 id：每次对账都会插入一条新 recorded 记录
    （保留历史），按 recon_id 查会每次都"没找到"从而刷单。
    """
    exist = conn.execute(
        """SELECT t.id FROM tickets t
           JOIN settlement_reconciliations r ON r.id = t.ref_id
           WHERE t.ref_type='settlement_recon' AND r.batch_id=?
             AND t.status IN ('open','pending','escalated')
           ORDER BY t.id DESC LIMIT 1""",
        (batch_id,)).fetchone()
    if exist:
        return int(exist["id"]), False

    prio = priority_for(diff)
    sign = "通道多给" if diff > 0 else "通道少给"
    subject = f"对账差异 批次 {batch_id}：差 {abs(diff):.2f}（{sign}）"
    body = (
        f"批次 {batch_id}（订单 #{order_id}）对账不平。\n"
        f"我方合计 {internal_total:.2f}，通道合计 {provider_total:.2f}，差额 {diff:+.2f}（{sign}）。\n"
        f"处置入口：工作台「财务」页的对账处理台（对账记录 #{recon_id}）。"
    )
    cur = conn.execute(
        """INSERT INTO tickets(user_id, subject, body, status, priority, source, ref_type, ref_id)
           VALUES (NULL, ?, ?, 'open', ?, 'reconcile', 'settlement_recon', ?)""",
        (subject, body, prio, recon_id))
    ticket_id = cur.lastrowid
    tickets_sla.apply_policy(conn, ticket_id, priority=prio)
    conn.execute(
        "INSERT INTO ticket_events(ticket_id, event, detail) VALUES (?,?,?)",
        (ticket_id, "reconcile_diff",
         f"批次 {batch_id} diff={diff:+.2f} internal={internal_total:.2f} provider={provider_total:.2f}"))
    notify.notify(
        "settlement.diff",
        subject,
        f"{body}\n优先级 {prio}，已按 SLA 排进工单队列。",
        link="/static/app.html#finance",
        ref_type="ticket", ref_id=ticket_id,
        dedupe_key=f"settle:{batch_id}:diff:{recon_id}", conn=conn)
    return int(ticket_id), True


def reconcile_batch(batch_id, provider_total=None, source="manual", detail=None):
    """对一批分账做对账。

    `provider_total` 给了就按它算（人工录入 / 通道回调）；没给就取该批次最近一次
    录入过的通道总额；仍然没有 → 记 `pending`（等通道数据，不算差异也不建单）。
    """
    with get_conn() as conn:
        batch = _batch(conn, batch_id)
        if not batch:
            raise ValueError("batch_not_found")
        internal_total = _internal_total(conn, batch_id)

        if provider_total is None:
            last = conn.execute(
                """SELECT provider_total FROM settlement_reconciliations
                   WHERE batch_id=? AND provider_total IS NOT NULL ORDER BY id DESC LIMIT 1""",
                (batch_id,)).fetchone()
            if last:
                provider_total = float(last["provider_total"])

        cur = conn.execute(
            """INSERT INTO settlement_reconciliations(provider, batch_id, internal_total, provider_total, diff, status, detail_json, tolerance)
               VALUES (?,?,?,?,?,?,?,?)""",
            (batch.get("provider") or "mock", batch_id, internal_total,
             None if provider_total is None else round(float(provider_total), 2),
             None if provider_total is None else round(float(provider_total) - internal_total, 2),
             "pending" if provider_total is None else "matched",
             json.dumps(detail or {}, ensure_ascii=False), TOLERANCE))
        recon_id = cur.lastrowid

        out = {"batch_id": batch_id, "recon_id": recon_id, "internal_total": internal_total,
               "provider_total": None if provider_total is None else round(float(provider_total), 2)}
        if provider_total is None:
            out["status"] = "pending"
            out["ticket_id"] = None
            conn.commit()
            return out

        diff = round(float(provider_total) - internal_total, 2)
        out["diff"] = diff
        if abs(diff) <= TOLERANCE:
            out["status"] = "matched"
            out["ticket_id"] = None
            conn.execute("UPDATE settlement_reconciliations SET updated_at=datetime('now') WHERE id=?", (recon_id,))
            conn.commit()
            return out

        ticket_id, created = _open_diff_ticket(
            conn, recon_id, batch_id, batch["order_id"], internal_total, float(provider_total), diff)
        conn.execute("UPDATE settlement_reconciliations SET status='diff', ticket_id=? WHERE id=?",
                     (ticket_id, recon_id))
        conn.commit()
        out.update({"status": "diff", "ticket_id": ticket_id, "ticket_created": created,
                    "priority": priority_for(diff)})
    return out


def reconcile_all_submitted():
    """后台兜底：把所有还挂着的 submitted 批次各自对账一遍（没通道数据就留 pending）。"""
    with get_conn() as conn:
        rows = conn.execute("SELECT DISTINCT batch_id FROM settlement_batches WHERE status='submitted'").fetchall()
    out = []
    for r in rows:
        try:
            out.append(reconcile_batch(r["batch_id"]))
        except Exception as e:  # 单批次出问题不能拖垮整轮
            out.append({"batch_id": r["batch_id"], "error": str(e)})
    return out


async def settlement_reconcile_task():
    while True:
        try:
            reconcile_all_submitted()
        except Exception:
            pass
        await asyncio.sleep(600)


# ---------------------------------------------------------------- 人工处理台
def list_recons(status=None, limit=100):
    sql = """SELECT r.*, t.status AS ticket_status, t.priority AS ticket_priority,
                    t.sla_due_at, t.resolution_due_at, t.escalate_level, t.assignee_id,
                    b.order_id
             FROM settlement_reconciliations r
             LEFT JOIN tickets t ON t.id = r.ticket_id
             LEFT JOIN settlement_batches b ON b.batch_id = r.batch_id"""
    args = []
    if status:
        sql += " WHERE r.status=?" if status != "open" else " WHERE r.status IN ('pending','diff')"
        if status != "open":
            args.append(status)
    sql += " ORDER BY r.id DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, tuple(args)).fetchall()]


def stats():
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT status, COUNT(*) n, COALESCE(SUM(ABS(diff)),0) amt
               FROM settlement_reconciliations GROUP BY status""").fetchall()
        open_t = conn.execute(
            """SELECT COUNT(*) c FROM tickets WHERE source='reconcile'
               AND status IN ('open','pending','escalated')""").fetchone()["c"]
        batches = conn.execute(
            "SELECT COUNT(DISTINCT batch_id) c FROM settlement_batches WHERE status='submitted'").fetchone()["c"]
    by = {r["status"] or "unknown": {"count": r["n"], "amount": round(float(r["amt"]), 2)} for r in rows}
    pending = by.get("pending", {"count": 0})["count"] + by.get("diff", {"count": 0})["count"]
    return {
        "by_status": by,
        "open_count": pending,
        "diff_count": by.get("diff", {"count": 0})["count"],
        "diff_amount": by.get("diff", {"amount": 0.0})["amount"],
        "matched_count": by.get("matched", {"count": 0})["count"],
        "resolved_count": by.get("resolved", {"count": 0})["count"]
                         + by.get("ignored", {"count": 0})["count"],
        "open_reconcile_tickets": open_t,
        "batches_submitted": batches,
        "tolerance": TOLERANCE,
    }


def resolve_recon(recon_id, resolution, note="", operator_id=None):
    """处置一条对账记录。返回 {ok, recon_id, resolution, ticket_id, ticket_closed}。"""
    resolution = (resolution or "").strip()
    if resolution not in RESOLUTIONS:
        raise ValueError("bad_resolution")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM settlement_reconciliations WHERE id=?", (recon_id,)).fetchone()
        if not row:
            raise ValueError("recon_not_found")
        if row["status"] in ("resolved", "ignored"):
            raise ValueError("recon_already_resolved")
        if row["status"] not in OPEN_RECON:
            raise ValueError("recon_not_actionable")   # matched 不需要处置

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        reposted = 0
        if resolution == "repost":
            # 打回 pending 让它重新进下一次提交；只动 settlement_* 这几个结算字段
            cur = conn.execute(
                """UPDATE revenue_splits SET settlement_status='pending', settlement_batch_id=NULL,
                   settlement_tx_id=NULL, settled_at=NULL
                   WHERE settlement_batch_id=?""", (row["batch_id"],))
            reposted = cur.rowcount
            conn.execute("UPDATE settlement_batches SET status='reposted', updated_at=datetime('now') WHERE batch_id=?",
                         (row["batch_id"],))

        new_status = "ignored" if resolution == "ignore" else "resolved"
        conn.execute(
            """UPDATE settlement_reconciliations
               SET status=?, resolution=?, resolution_note=?, operator_id=?, resolved_at=?, updated_at=datetime('now')
               WHERE id=?""",
            (new_status, resolution, note, operator_id, now, recon_id))

        ticket_closed = False
        if row["ticket_id"]:
            t = conn.execute("SELECT id, status, subject FROM tickets WHERE id=?", (row["ticket_id"],)).fetchone()
            if t and t["status"] != "closed":
                conn.execute("UPDATE tickets SET status='closed', closed_at=?, updated_at=datetime('now') WHERE id=?",
                             (now, t["id"]))
                conn.execute(
                    "INSERT INTO ticket_events(ticket_id, event, detail) VALUES (?,?,?)",
                    (t["id"], "recon_resolved", f"处置={resolution} 备注={note} 操作人={operator_id}"))
                ticket_closed = True
            notify.notify(
                "settlement.resolved",
                f"对账差异已处置 #{recon_id}（{resolution}）",
                f"批次 {row['batch_id']}：{note or '无备注'}。操作人 #{operator_id}。",
                link="/static/app.html#finance",
                ref_type="ticket", ref_id=row["ticket_id"],
                dedupe_key=f"settle:{row['batch_id']}:resolved:{recon_id}", conn=conn)
        conn.commit()
    return {"ok": True, "recon_id": recon_id, "resolution": resolution, "status": new_status,
            "ticket_id": row["ticket_id"], "ticket_closed": ticket_closed, "resplits_reset": reposted}
