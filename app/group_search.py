"""R60：群消息搜索 + 「待办我」聚合。

两件事都只读，不改任何业务状态：
- `search`：按关键词/人/类型/时间段/任务卡在群消息里翻；中文不用分词，直接 LIKE 子串匹配
  （群消息是短句，装 FTS5 的 trigram 反而要求查询 ≥3 字，「孔位」这种两字词搜不到）。
- `inbox`：把「我」在所有群里欠着的事收成一页——我负责且没做完的任务卡，
  以及别人点了我的名、我还没读的消息。
"""

from datetime import datetime, timedelta

from app.db import get_conn

MAX_LIMIT = 100
WIN_BEFORE = 30
WIN_AFTER = 50


def _escape(q: str) -> str:
    r"""LIKE 的通配符要转义，否则搜 `100%` 会把整库翻出来。"""
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(content: str, q: str) -> str:
    """截一小段带上下文的文字，首尾用 … 标记被截断。"""
    c = (content or "").replace("\n", " ")
    if not q:
        return c[:120] + ("…" if len(c) > 120 else "")
    pos = c.lower().find(q.lower())
    if pos < 0:
        return c[:120] + ("…" if len(c) > 120 else "")
    start = max(0, pos - WIN_BEFORE)
    end = min(len(c), pos + len(q) + WIN_AFTER)
    return ("…" if start else "") + c[start:end] + ("…" if end < len(c) else "")


def search(q: str = "", gid: int | None = None, mid: int | None = None,
           kind: str | None = None, since: str | None = None, until: str | None = None,
           task_id: int | None = None, limit: int = 50, offset: int = 0) -> dict:
    """`q` 为空时等价于「最近的 n 条」，这样搜索框清空还能当消息列表用。"""
    q = (q or "").strip()
    limit = max(1, min(int(limit or 50), MAX_LIMIT))
    offset = max(0, int(offset or 0))

    where = ["m.revoked_at IS NULL"]
    params: list = []
    if gid:
        where.append("m.group_id=?")
        params.append(int(gid))
    if mid:
        where.append("m.member_id=?")
        params.append(int(mid))
    if kind:
        where.append("m.kind=?")
        params.append(kind)
    if since:
        where.append("m.created_at >= ?")
        params.append(str(since)[:10])
    if until:
        try:
            d = datetime.strptime(str(until)[:10], "%Y-%m-%d") + timedelta(days=1)
            where.append("m.created_at < ?")
            params.append(d.strftime("%Y-%m-%d"))
        except ValueError:
            pass
    if task_id:
        # 卡片消息本身挂着 task_id（media_json），时间线里也记着证据（message_id）
        where.append("(json_extract(COALESCE(m.media_json,'{}'),'$.task_id')=?"
                     " OR EXISTS (SELECT 1 FROM group_task_events e WHERE e.message_id=m.id AND e.task_id=?))")
        params += [int(task_id), int(task_id)]
    if q:
        where.append("m.content LIKE ? ESCAPE '\\'")
        params.append("%" + _escape(q) + "%")

    sql_where = " AND ".join(where)
    with get_conn() as conn:
        total = conn.execute("SELECT COUNT(*) AS n FROM group_messages m WHERE " + sql_where,
                             params).fetchone()["n"]
        rows = conn.execute(
            "SELECT m.id, m.group_id, m.member_id, m.role, m.kind, m.content, m.created_at,"
            " m.media_json, b.name AS member_name, g.name AS group_name"
            " FROM group_messages m"
            " LEFT JOIN chat_members b ON b.id=m.member_id"
            " LEFT JOIN chat_groups g ON g.id=m.group_id"
            " WHERE " + sql_where + " ORDER BY m.id DESC LIMIT ? OFFSET ?",
            params + [limit, offset]).fetchall()
        hits = []
        for r in rows:
            d = dict(r)
            d["text"] = _snippet(d.pop("content"), q)
            d["task_id"] = None
            try:
                import json as _json
                d["task_id"] = (_json.loads(d.pop("media_json") or "{}") or {}).get("task_id")
            except Exception:
                d.pop("media_json", None)
            if not d["task_id"]:
                ev = conn.execute("SELECT task_id FROM group_task_events WHERE message_id=? LIMIT 1",
                                  (d["id"],)).fetchone()
                if ev:
                    d["task_id"] = ev["task_id"]
            hits.append(d)
    return {"q": q, "total": int(total or 0), "limit": limit, "offset": offset, "hits": hits}


def _my_members(conn) -> dict[int, dict]:
    """每个群里「我」是谁：沿用全站约定——群里第一个 human 就是本人。"""
    rows = conn.execute("SELECT id, group_id, name, last_read_id FROM chat_members"
                        " WHERE kind='human' ORDER BY group_id, id").fetchall()
    out: dict[int, dict] = {}
    for r in rows:
        out.setdefault(int(r["group_id"]), dict(r))
    return out


def inbox(as_member: int | None = None, limit: int = 40) -> dict:
    """待办我：我负责的任务卡 + 点了我的名还没读的消息。"""
    limit = max(1, min(int(limit or 40), MAX_LIMIT))
    with get_conn() as conn:
        mine = _my_members(conn)
        group_names = {int(r["id"]): r["name"] for r in
                       conn.execute("SELECT id, name FROM chat_groups").fetchall()}

        tasks = []
        trows = conn.execute(
            "SELECT t.*, g.name AS group_name, b.name AS owner_name"
            " FROM group_tasks t JOIN chat_groups g ON g.id=t.group_id"
            " LEFT JOIN chat_members b ON b.id=t.owner_mid"
            " WHERE t.status IN ('todo','doing','blocked')"
            " ORDER BY CASE t.status WHEN 'doing' THEN 0 WHEN 'blocked' THEN 1 ELSE 2 END,"
            " t.priority='urgent' DESC, t.priority='high' DESC, t.id DESC").fetchall()
        for r in trows:
            d = dict(r)
            me = mine.get(int(d["group_id"]))
            if not me:
                continue
            # 我负责的：负责人是我；或者是我建的但没人接（creator 是我、owner 空）
            mine_owner = d["owner_mid"] is not None and int(d["owner_mid"]) == int(me["id"])
            orphan = d["owner_mid"] is None and d["created_by"] is not None \
                and int(d["created_by"]) == int(me["id"])
            if as_member is not None:
                mine_owner = d["owner_mid"] is not None and int(d["owner_mid"]) == int(as_member)
                orphan = False
            if mine_owner or orphan:
                d["mine_kind"] = "owner" if mine_owner else "unassigned"
                tasks.append(d)

        mentions = []
        unread_n = 0
        for gid, me in mine.items():
            last = int(me.get("last_read_id") or 0)
            rows = conn.execute(
                "SELECT m.id, m.group_id, m.member_id, m.content, m.created_at, b.name AS member_name"
                " FROM group_messages m LEFT JOIN chat_members b ON b.id=m.member_id"
                " WHERE m.group_id=? AND m.revoked_at IS NULL"
                " AND (m.member_id IS NULL OR m.member_id<>?)"
                " AND m.content LIKE ? ESCAPE '\\' ORDER BY m.id DESC LIMIT 10",
                (gid, int(me["id"]), "%@" + _escape(me["name"]) + "%")).fetchall()
            for r in rows:
                d = dict(r)
                d["group_name"] = group_names.get(int(gid), "")
                d["unread"] = int(d["id"]) > last
                d["text"] = _snippet(d.pop("content"), "")
                if d["unread"]:
                    unread_n += 1
                mentions.append(d)
    mentions.sort(key=lambda x: (not x["unread"], -x["id"]))
    mentions = mentions[:limit]
    tasks = tasks[:limit]
    # 角标只数「真欠着的」：任务卡 + 没读的 @ 我；已经读过还留在列表里只是方便回看
    return {"tasks": tasks, "mentions": mentions, "unread": unread_n,
            "count": len(tasks) + unread_n}
