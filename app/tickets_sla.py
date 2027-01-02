"""工单 SLA：计时口径 + 临近提醒 + 超时升级。

时间口径：库里所有时间都是 `datetime('now')` 的 UTC 朴素字符串（`YYYY-MM-DD HH:MM:SS`），
本模块统一用 UTC 朴素时间计算，不做本地时区换算——否则跨时区部署时差一小时就全错。

SLA 策略（按优先级，首次响应 / 解决）：

| 优先级 | 首次响应 | 解决 |
|---|---|---|
| urgent | 1 h | 4 h |
| high   | 4 h | 12 h |
| normal | 8 h | 48 h |
| low    | 24 h | 72 h |

两条计时线：
- **首次响应线**（未回复前）：到期未回复 → `breach` + 升级到 L1（值班）；
- **解决线**（已回复后）：到期未关闭 → 升级到 L2（主管）；再超一个窗口 → L3（管理者代表）。

"临近"= 剩余不足窗口的 25%，每个计时线只提醒一次（靠 `ticket_events` 去重），
避免后台任务每分钟刷一遍事件表。
"""
from datetime import datetime, timedelta, timezone

from app import notify, oncall
from app.db import get_conn

UTC_FMT = "%Y-%m-%d %H:%M:%S"
OPEN_STATES = ("open", "pending", "escalated")

POLICY = {
    "urgent": {"respond": 1, "resolve": 4},
    "high": {"respond": 4, "resolve": 12},
    "normal": {"respond": 8, "resolve": 48},
    "low": {"respond": 24, "resolve": 72},
}
WARN_RATIO = 0.25

LEVEL_NAMES = {0: "未升级", 1: "L1 值班", 2: "L2 主管", 3: "L3 管理者代表"}


def _now(now=None):
    n = now or datetime.now(timezone.utc)
    return n.replace(tzinfo=None, microsecond=0)


def _parse(value):
    if not value:
        return None
    return datetime.strptime(str(value)[:19], UTC_FMT)


def _fmt(dt):
    return dt.strftime(UTC_FMT)


def policy_for(priority):
    return POLICY.get((priority or "normal").lower(), POLICY["normal"])


def _event(conn, ticket_id, event, from_level=None, to_level=None, detail=""):
    conn.execute(
        "INSERT INTO ticket_events(ticket_id, event, from_level, to_level, detail) VALUES (?,?,?,?,?)",
        (ticket_id, event, from_level, to_level, detail))


def _has_event(conn, ticket_id, event):
    return conn.execute("SELECT 1 FROM ticket_events WHERE ticket_id=? AND event=? LIMIT 1",
                        (ticket_id, event)).fetchone() is not None


def apply_policy(conn, ticket_id, priority=None, created_at=None):
    """创建工单时落 SLA 两个到期时间；优先级改了也调它重算。"""
    row = conn.execute("SELECT id, priority, created_at, status FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if not row:
        return None
    prio = (priority or row["priority"] or "normal").lower()
    if prio not in POLICY:
        prio = "normal"
    start = _parse(created_at or row["created_at"]) or _now()
    p = policy_for(prio)
    respond_due = start + timedelta(hours=p["respond"])
    resolve_due = start + timedelta(hours=p["resolve"])
    conn.execute(
        """UPDATE tickets SET priority=?, sla_hours=?, resolution_hours=?, sla_due_at=?, resolution_due_at=?
           WHERE id=?""", (prio, p["respond"], p["resolve"], _fmt(respond_due), _fmt(resolve_due), ticket_id))
    _event(conn, ticket_id, "sla_set", detail=f"{prio}: respond {p['respond']}h / resolve {p['resolve']}h")
    return {"priority": prio, "sla_hours": p["respond"], "resolution_hours": p["resolve"],
            "sla_due_at": _fmt(respond_due), "resolution_due_at": _fmt(resolve_due)}


def mark_first_response(conn, ticket_id, at=None):
    """第一次对外回复即视为已响应；重复调用不改时间（保留真实首响）。"""
    row = conn.execute("SELECT first_response_at, status FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if not row or row["first_response_at"]:
        return False
    ts = _fmt(_now(at))
    conn.execute("UPDATE tickets SET first_response_at=? WHERE id=?", (ts, ticket_id))
    _event(conn, ticket_id, "first_response", detail=ts)
    return True


def state(row, now=None):
    """单张工单的 SLA 视图（row 可以来自任意查询，只要带这几个字段）。"""
    now = _now(now)
    status = row["status"]
    respond_due = _parse(row["sla_due_at"])
    resolve_due = _parse(row["resolution_due_at"])
    responded = bool(row["first_response_at"])
    out = {
        "id": row["id"],
        "status": status,
        "priority": row["priority"] or "normal",
        "first_response_at": row["first_response_at"],
        "escalate_level": int(row["escalate_level"] or 0),
        "escalate_level_name": LEVEL_NAMES.get(int(row["escalate_level"] or 0), "未升级"),
        "respond_due_at": row["sla_due_at"],
        "resolve_due_at": row["resolution_due_at"],
    }
    if status == "closed":
        out.update({"next_target": "closed", "remaining_seconds": 0, "breached": bool(row["breach_at"]),
                    "warning": False})
        return out

    if not responded:
        target, due, window = "respond", respond_due, (row["sla_hours"] or 0) * 3600
        if resolve_due:  # 解决线始终先报出来，便于看整体
            out["resolve_remaining_seconds"] = int((resolve_due - now).total_seconds())
    else:
        target, due, window = "resolve", resolve_due, (row["resolution_hours"] or 0) * 3600
        if respond_due:
            out["respond_remaining_seconds"] = int((respond_due - now).total_seconds())

    if not due:
        out.update({"next_target": target, "remaining_seconds": None, "breached": False, "warning": False})
        return out

    remaining = int((due - now).total_seconds())
    out.update({
        "next_target": target,
        "remaining_seconds": remaining,
        "breached": remaining <= 0,
        "warning": (0 < remaining <= (window or 0) * WARN_RATIO),
        "progress": round(1 - max(remaining, 0) / window, 4) if window else None,
    })
    out["respond_remaining_seconds"] = int((respond_due - now).total_seconds()) if respond_due else None
    out["resolve_remaining_seconds"] = int((resolve_due - now).total_seconds()) if resolve_due else None
    return out


def _escalate(conn, row, to_level, reason):
    from_level = int(row["escalate_level"] or 0)
    ts = _fmt(_now())
    conn.execute("UPDATE tickets SET escalate_level=?, escalated_at=?, status='escalated' WHERE id=?",
                 (to_level, ts, row["id"]))
    _event(conn, row["id"], "escalated", from_level, to_level, reason)
    out = {"ticket_id": row["id"], "from": from_level,
           "to": to_level, "level_name": LEVEL_NAMES.get(to_level), "reason": reason}
    # 值班表自动派单：命中当班人就把工单挂给他，并单独给他发一条"你接手了"的站内信
    assignee = oncall.assignee_for(conn, to_level, ts)
    if assignee:
        conn.execute("UPDATE tickets SET assignee_id=?, updated_at=datetime('now') WHERE id=?",
                     (assignee, row["id"]))
        _event(conn, row["id"], "assigned", detail=f"oncall L{to_level} → user {assignee}")
        notify.notify_to(
            assignee, "ticket.assigned",
            f"你接手了工单 #{row['id']}（{LEVEL_NAMES.get(to_level)}）",
            f"「{row['subject']}」按值班表自动派给你，原因：{reason}。",
            link=f"/hud/status.html#ticket-{row['id']}",
            ref_type="ticket", ref_id=row["id"],
            dedupe_key=f"ticket:{row['id']}:assigned:{to_level}", conn=conn)
        out["assignee_id"] = assignee
    return out


def sweep_once(now=None):
    """扫一遍未关闭工单：发临近提醒、记超时、升级。后台任务与手动补偿共用。"""
    now = _now(now)
    res = {"scanned": 0, "due_soon": 0, "breached": 0, "escalated": [], "checked_at": _fmt(now)}
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM tickets WHERE status IN ('open','pending','escalated')").fetchall()
        for row in rows:
            res["scanned"] += 1
            st = state(row, now)
            if st["next_target"] == "closed":
                continue
            target = st["next_target"]

            if st.get("warning"):
                key = f"due_soon:{target}"
                if not _has_event(conn, row["id"], key):
                    _event(conn, row["id"], key,
                           detail=f"{target} 剩余 {st['remaining_seconds']}s，优先级 {st['priority']}")
                    notify.notify(
                        "ticket.sla_warning",
                        f"SLA 临近：工单 #{row['id']} 剩余 {max(st['remaining_seconds'], 0) // 60} 分钟",
                        f"「{row['subject']}」{target} 线剩余 {st['remaining_seconds']}s，"
                        f"优先级 {st['priority']}，请尽快处理。",
                        link=f"/hud/status.html#ticket-{row['id']}",
                        ref_type="ticket", ref_id=row["id"],
                        dedupe_key=f"ticket:{row['id']}:{key}", conn=conn)
                    res["due_soon"] += 1

            if st.get("breached"):
                if not row["breach_at"]:
                    conn.execute("UPDATE tickets SET breach_at=?, status='escalated' WHERE id=?",
                                 (_fmt(now), row["id"]))
                    _event(conn, row["id"], "breach", detail=f"{target} 超时")
                    notify.notify(
                        "ticket.sla_breach",
                        f"SLA 超时：工单 #{row['id']} 已破线",
                        f"「{row['subject']}」{target} 线超时 {-st['remaining_seconds'] // 60} 分钟，"
                        f"优先级 {st['priority']}。",
                        link=f"/hud/status.html#ticket-{row['id']}",
                        ref_type="ticket", ref_id=row["id"],
                        dedupe_key=f"ticket:{row['id']}:breach:{target}", conn=conn)
                    res["breached"] += 1
                want = 1 if target == "respond" else 2
                # 解决线再超一个窗口，升到 L3
                if target == "resolve" and row["resolution_hours"]:
                    overdue = -st["remaining_seconds"]
                    if overdue >= row["resolution_hours"] * 3600:
                        want = 3
                if int(row["escalate_level"] or 0) < want:
                    esc = _escalate(conn, row, want, f"{target} 超时 → {LEVEL_NAMES.get(want)}")
                    notify.notify(
                        "ticket.sla_escalated",
                        f"工单 #{row['id']} 升级至 {esc['level_name']}",
                        f"「{row['subject']}」因 {target} 超时由 {LEVEL_NAMES.get(esc['from'])} 升到 "
                        f"{esc['level_name']}，请按值班流程接管。",
                        link=f"/hud/status.html#ticket-{row['id']}",
                        ref_type="ticket", ref_id=row["id"],
                        dedupe_key=f"ticket:{row['id']}:escalate:{want}", conn=conn)
                    res["escalated"].append(esc)
        conn.commit()
    res["escalated_count"] = len(res["escalated"])
    return res


def summary(now=None):
    """给管理台/状态页用：按状态与优先级统计，附带超时与临近数量。"""
    now = _now(now)
    out = {"total_open": 0, "breached": 0, "warning": 0, "escalated": 0,
           "by_priority": {k: 0 for k in POLICY}, "next_due": None, "checked_at": _fmt(now)}
    soonest = None
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM tickets WHERE status IN ('open','pending','escalated')").fetchall()
    for row in rows:
        st = state(row, now)
        out["total_open"] += 1
        out["by_priority"][st["priority"]] = out["by_priority"].get(st["priority"], 0) + 1
        if st.get("breached"):
            out["breached"] += 1
        elif st.get("warning"):
            out["warning"] += 1
        if int(row["escalate_level"] or 0) > 0:
            out["escalated"] += 1
        rem = st.get("remaining_seconds")
        if rem is not None and (soonest is None or rem < soonest[0]):
            soonest = (rem, row["id"], row["status"], st["priority"])
    if soonest:
        out["next_due"] = {"ticket_id": soonest[1], "status": soonest[2],
                           "priority": soonest[3], "remaining_seconds": soonest[0]}
    out["notify"] = notify.stats("ticket")
    out["oncall"] = oncall.snapshot(now)
    return out


def sweep_task():
    """后台任务入口（每分钟由 tasks_boot 调用一次，_wrap 内部再睡 60s）。"""
    return sweep_once()
