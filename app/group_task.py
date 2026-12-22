"""群任务卡（R59）。

群里真正缺的不是「再说一句」，而是**这件事到底做完了没有**。
@AI 问十句，结论散在滚动条上面；任务卡把一条任务钉成一张卡：

- 谁接的（owner）、到哪一步（todo/doing/blocked/done）、什么时候要（due）；
- 每一步都留在时间线上，**每条 AI 回答都是证据**（`message_id` 指回那条群消息）；
- 卡片挂在群里是一条 `kind='task'` 的消息，消息里只放 `task_id`，状态永远回表取——
  和红包一个套路：账本只有一份，卡片只是个窗口。

和群聊的关系：前端发消息时带上 `task_id`，这条人类问题与 AI 的回答就自动进该任务的时间线，
状态还是 `todo` 的会被推到 `doing`——不用谁手工点「开始」。
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.db import get_conn
from app.group_chat import GroupError, _insert_msg

STATUSES = ("todo", "doing", "blocked", "done")
PRIORITIES = ("low", "normal", "high")
LABEL = {"todo": "待开始", "doing": "进行中", "blocked": "卡住了", "done": "已完成"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _me(conn, gid: int, member_id: int | None) -> int | None:
    if member_id:
        return int(member_id)
    row = conn.execute("SELECT id FROM chat_members WHERE group_id=? AND kind='human'"
                       " ORDER BY id LIMIT 1", (gid,)).fetchone()
    return int(row["id"]) if row else None


def _row(conn, gid: int, tid: int):
    r = conn.execute("SELECT * FROM group_tasks WHERE id=? AND group_id=?", (tid, gid)).fetchone()
    if not r:
        raise GroupError("task_not_found")
    return r


def _card(conn, t, events: int = 3) -> dict:
    owner = conn.execute("SELECT name, kind, hue FROM chat_members WHERE id=?",
                         (t["owner_mid"],)).fetchone() if t["owner_mid"] else None
    last = conn.execute(
        "SELECT e.*, m.name FROM group_task_events e LEFT JOIN chat_members m ON m.id=e.member_id"
        " WHERE e.task_id=? ORDER BY e.id DESC LIMIT ?", (t["id"], events)).fetchall()
    total = conn.execute("SELECT COUNT(*) AS n FROM group_task_events WHERE task_id=?",
                         (t["id"],)).fetchone()["n"]
    return {
        "id": t["id"], "group_id": t["group_id"], "title": t["title"], "brief": t["brief"] or "",
        "owner_mid": t["owner_mid"], "owner": (owner["name"] if owner else ""),
        "owner_kind": (owner["kind"] if owner else ""), "owner_hue": (owner["hue"] if owner else 265),
        "status": t["status"], "status_label": LABEL.get(t["status"], t["status"]),
        "priority": t["priority"], "due_at": t["due_at"],
        "created_at": t["created_at"], "updated_at": t["updated_at"],
        "events": total,
        "last": [{"kind": e["kind"], "text": (e["text"] or "")[:160], "name": e["name"] or "",
                  "member_id": e["member_id"], "message_id": e["message_id"],
                  "created_at": e["created_at"]} for e in reversed(last)],
    }


def _pub(gid: int, tid: int) -> None:
    from app import group_bus
    try:
        with get_conn() as conn:
            t = _row(conn, gid, tid)
            card = _card(conn, t)
    except GroupError:
        return
    group_bus.publish(gid, {"type": "task", "group_id": gid, "task_id": tid, "task": card})


def _event(conn, tid: int, kind: str, text: str = "", member_id: int | None = None,
           message_id: int | None = None) -> None:
    conn.execute("INSERT INTO group_task_events(task_id, kind, text, member_id, message_id, created_at)"
                 " VALUES (?,?,?,?,?,?)", (tid, kind, text, member_id, message_id, _now()))
    conn.execute("UPDATE group_tasks SET updated_at=? WHERE id=?", (_now(), tid))


def create(gid: int, title: str, brief: str = "", owner_mid: int | None = None,
           priority: str = "normal", due_at: str | None = None,
           created_by: int | None = None) -> dict:
    title = (title or "").strip()[:80]
    if not title:
        raise GroupError("title_required")
    priority = (priority or "normal")
    if priority not in PRIORITIES:
        raise GroupError("bad_priority")   # 别静默降级：写错了要报出来，不然优先级白填
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise GroupError("group_not_found")
        by = _me(conn, gid, created_by)
        if owner_mid and not conn.execute("SELECT id FROM chat_members WHERE id=? AND group_id=?",
                                          (owner_mid, gid)).fetchone():
            raise GroupError("member_not_found")
        tid = conn.execute(
            "INSERT INTO group_tasks(group_id, title, brief, owner_mid, status, priority, due_at,"
            " created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (gid, title, (brief or "").strip()[:2000], owner_mid, "todo", priority,
             due_at or None, by, _now(), _now())).lastrowid
        _event(conn, tid, "created", title, by)
        conn.commit()
        t = _row(conn, gid, tid)
        card = _card(conn, t)
        gmid = _insert_msg(conn, gid, by, "human", f"[任务] {title}", "task", {"task_id": tid})
    _pub(gid, tid)
    return {"ok": True, "task": card, "message_id": gmid}


def list_tasks(gid: int, status: str | None = None, limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM group_tasks WHERE group_id=?"
    args: list = [gid]
    if status in STATUSES:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY CASE status WHEN 'doing' THEN 0 WHEN 'todo' THEN 1 WHEN 'blocked' THEN 2" \
           " ELSE 3 END, id DESC LIMIT ?"
    args.append(limit)
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
        return [_card(conn, t) for t in rows]


def detail(gid: int, tid: int) -> dict:
    with get_conn() as conn:
        t = _row(conn, gid, tid)
        card = _card(conn, t, events=200)
        rows = conn.execute(
            "SELECT e.*, m.name FROM group_task_events e LEFT JOIN chat_members m ON m.id=e.member_id"
            " WHERE e.task_id=? ORDER BY e.id", (tid,)).fetchall()
    card["timeline"] = [{"id": r["id"], "kind": r["kind"], "text": r["text"] or "",
                         "name": r["name"] or "", "member_id": r["member_id"],
                         "message_id": r["message_id"], "created_at": r["created_at"]} for r in rows]
    return card


def update(gid: int, tid: int, status: str | None = None, owner_mid: int | None = None,
           title: str | None = None, brief: str | None = None, priority: str | None = None,
           due_at: str | None = None, by_member: int | None = None) -> dict:
    sets, args = [], []
    if status is not None:
        if status not in STATUSES:
            raise GroupError("bad_status")
        sets.append("status=?"); args.append(status)
    if owner_mid is not None:
        sets.append("owner_mid=?"); args.append(owner_mid or None)
    if title is not None:
        v = (title or "").strip()[:80]
        if not v:
            raise GroupError("title_required")
        sets.append("title=?"); args.append(v)
    if brief is not None:
        sets.append("brief=?"); args.append((brief or "").strip()[:2000])
    if priority is not None:
        if priority not in PRIORITIES:
            raise GroupError("bad_priority")
        sets.append("priority=?"); args.append(priority)
    if due_at is not None:
        sets.append("due_at=?"); args.append(due_at or None)
    if not sets:
        raise GroupError("nothing_to_update")
    with get_conn() as conn:
        _row(conn, gid, tid)
        by = _me(conn, gid, by_member)
        if owner_mid is not None and owner_mid:
            if not conn.execute("SELECT id FROM chat_members WHERE id=? AND group_id=?",
                                (owner_mid, gid)).fetchone():
                raise GroupError("member_not_found")
        conn.execute(f"UPDATE group_tasks SET {', '.join(sets)}, updated_at=? WHERE id=?",
                     (*args, _now(), tid))
        if status is not None:
            _event(conn, tid, "status", LABEL.get(status, status), by)
        elif owner_mid is not None:
            nm = conn.execute("SELECT name FROM chat_members WHERE id=?", (owner_mid,)).fetchone()
            _event(conn, tid, "accepted", f"交给了 {nm['name'] if nm else '谁'}", by)
        conn.commit()
        card = _card(conn, _row(conn, gid, tid))
    _pub(gid, tid)
    return {"ok": True, "task": card}


def claim(gid: int, tid: int, member_id: int | None = None) -> dict:
    """接手：把 owner 设成自己，状态从 todo 推到 doing（已经是 doing 就不重复推）。"""
    with get_conn() as conn:
        t = _row(conn, gid, tid)
        me = _me(conn, gid, member_id)
        conn.execute("UPDATE group_tasks SET owner_mid=?, status=CASE WHEN status='todo'"
                     " THEN 'doing' ELSE status END, updated_at=? WHERE id=?", (me, _now(), tid))
        nm = conn.execute("SELECT name FROM chat_members WHERE id=?", (me,)).fetchone()
        _event(conn, tid, "accepted", f"{nm['name'] if nm else '有人'} 接手了", me)
        conn.commit()
        card = _card(conn, _row(conn, gid, tid))
    _pub(gid, tid)
    return {"ok": True, "task": card}


def note(gid: int, tid: int, text: str, member_id: int | None = None) -> dict:
    """在任务时间线上留一句话（不一定要发到群里刷屏）。"""
    text = (text or "").strip()[:2000]
    if not text:
        raise GroupError("text_required")
    with get_conn() as conn:
        _row(conn, gid, tid)
        me = _me(conn, gid, member_id)
        _event(conn, tid, "note", text, me)
        conn.commit()
        card = _card(conn, _row(conn, gid, tid))
    _pub(gid, tid)
    return {"ok": True, "task": card}


def link_message(gid: int, tid: int, message_id: int, kind: str = "ask",
                 text: str = "", member_id: int | None = None) -> dict:
    """把一条群消息记进任务时间线（人类提问 `ask`、AI 回答 `reply`）。

    顺带把 `todo` 推到 `doing`：有人已经在为它说话了，这张卡就不再是「还没人管」。
    """
    with get_conn() as conn:
        t = _row(conn, gid, tid)
        _event(conn, tid, kind, text, member_id, message_id)
        if t["status"] == "todo" and kind in ("ask", "reply"):
            conn.execute("UPDATE group_tasks SET status='doing', updated_at=? WHERE id=?",
                         (_now(), tid))
        conn.commit()
        card = _card(conn, _row(conn, gid, tid))
    _pub(gid, tid)
    return card


def of_message(gid: int, message_id: int) -> dict | None:
    """这条消息属于哪张任务卡（前端渲染时用，避免每张卡都去查一次）。"""
    with get_conn() as conn:
        r = conn.execute("SELECT task_id FROM group_task_events WHERE message_id=? LIMIT 1",
                         (message_id,)).fetchone()
    return {"task_id": r["task_id"]} if r else None


def card_for_media(gid: int, tid: int) -> dict | None:
    try:
        with get_conn() as conn:
            return _card(conn, _row(conn, gid, tid))
    except GroupError:
        return None


def sweep_status(gid: int, tid: int) -> dict:
    """给前端「让 AI 接手」用：返回一条能直接发进群的提示语。"""
    t = detail(gid, tid)
    who = t["owner"] or "AI 助手"
    return {"text": f"@{who} 任务《{t['title']}》{('：' + t['brief']) if t['brief'] else ''}。"
                    f"做到哪一步了？做完把结论和产出贴出来。"}

