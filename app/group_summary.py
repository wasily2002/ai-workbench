"""R61：长对话的滚动摘要。

群聊越聊越长，但喂给模型的上下文只有最近十几条——再往前发生过什么，模型就「失忆」。
做法不是把上下文放大（显存和时间都撑不住），而是**把聊过的部分压成一段纪要**：

- 每积累 `STEP` 条新消息，就把上一段「还没被摘要过」的消息压成一段 120 字以内的纪要；
- 纪要存表、带 `upto_msg_id`，下次只压它之后的新消息，整体是滚动的、不会重复压；
- 摘要优先用本机小模型改写；模型不可用（没加载/超时）就退回「抽取式」——
  按人挑关键句，虽然笨但永远能用，且不会编造。

`group_chat._context` 会把最新一条纪要作为「更早的群聊纪要」塞在上下文最前面。
"""

from __future__ import annotations

import re

from app.db import get_conn

STEP = 40          # 触发摘要的「新消息」条数
BATCH = 60         # 一次最多压多少条
KEEP_HEAD = 12     # 抽取式摘要最多保留多少句
MAX_CHARS = 400


def latest(gid: int) -> dict | None:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM group_summaries WHERE group_id=?"
                         " ORDER BY upto_msg_id DESC, id DESC LIMIT 1", (gid,)).fetchone()
    return dict(r) if r else None


def _pending(conn, gid: int, after_id: int, upto_id: int | None = None) -> list:
    sql = ("SELECT m.id, m.role, m.content, m.kind, b.name AS who FROM group_messages m"
           " LEFT JOIN chat_members b ON b.id=m.member_id"
           " WHERE m.group_id=? AND m.id>? AND m.revoked_at IS NULL")
    args: list = [gid, after_id]
    if upto_id:
        sql += " AND m.id<=?"
        args.append(upto_id)
    sql += " ORDER BY m.id LIMIT ?"
    args.append(BATCH)
    return conn.execute(sql, args).fetchall()


def _line(r) -> str:
    who = "我" if r["role"] == "human" else (r["who"] or "AI")
    kind = r["kind"] or "text"
    body = (r["content"] or "").replace("\n", " ").strip()
    if kind == "image":
        body = body or "（发了图片）"
    elif kind == "file":
        body = body or "（发了文件）"
    elif kind == "voice":
        body = body or "（发了语音）"
    elif kind == "video":
        body = body or "（发了视频）"
    elif kind == "task":
        body = body or "（建了任务卡）"
    elif kind == "redpacket":
        body = body or "（发了红包）"
    return f"{who}：{body[:120]}"


def _extractive(rows: list, prev: str = "") -> str:
    """抽取式：谁说了什么，按条数均匀取样，宁可少说也不瞎编。"""
    if not rows:
        return prev
    step = max(1, len(rows) // KEEP_HEAD)
    picked = [_line(r) for r in rows[::step]][:KEEP_HEAD]
    text = "；".join(picked)
    if prev:
        text = f"{prev.rstrip('。')}；{text}" if prev else text
    return text[:MAX_CHARS]


def _via_model(rows: list, prev: str = "") -> tuple[str, str]:
    """本机模型改写：只允许它做「压缩」，不许它加结论。失败就回落抽取式。"""
    body = "\n".join(_line(r) for r in rows)
    prompt = ("把下面这段群聊压成一条不超过 150 字的纪要，只写发生了什么、结论是什么，"
              "不要评价、不要加建议。\n" + (f"（更早的纪要：{prev}）\n" if prev else "") + body)
    try:
        from app import ai_local
        out = ai_local.chat([{"role": "user", "content": prompt}], max_tokens=220, temperature=0.2)
        text = (out or "").strip()
        text = re.sub(r"\s+", " ", text)
        if len(text) >= 20:
            return text[:MAX_CHARS], "model"
    except Exception:
        pass
    return _extractive(rows, prev), "extract"


def build(gid: int, upto_id: int | None = None, use_model: bool = True) -> dict:
    """压一段：从「上一条纪要的结尾」压到 `upto_id`（默认压到当前最新）。"""
    with get_conn() as conn:
        prev = conn.execute("SELECT * FROM group_summaries WHERE group_id=?"
                            " ORDER BY upto_msg_id DESC, id DESC LIMIT 1", (gid,)).fetchone()
        after = int(prev["upto_msg_id"]) if prev else 0
        if upto_id is None:
            r = conn.execute("SELECT MAX(id) AS m FROM group_messages WHERE group_id=?",
                             (gid,)).fetchone()
            upto_id = int(r["m"] or 0) if r else 0
        rows = _pending(conn, gid, after, upto_id)
        if not rows:
            return {"ok": False, "reason": "nothing_new", "summary": dict(prev) if prev else None}
        upto = int(rows[-1]["id"])
        if use_model:
            text, source = _via_model(rows, (prev["text"] if prev else ""))
        else:
            text, source = _extractive(rows, (prev["text"] if prev else "")), "extract"
        cur = conn.execute(
            "INSERT INTO group_summaries(group_id, upto_msg_id, from_msg_id, text, source)"
            " VALUES (?,?,?,?,?)", (gid, upto, after + 1, text, source))
        conn.commit()
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM group_summaries WHERE id=?", (new_id,)).fetchone()
    return {"ok": True, "summary": dict(row), "count": len(rows)}


def maybe(gid: int, use_model: bool = True) -> dict:
    """自动触发：攒够 STEP 条还没压过，就压一次。任何失败都静默（聊天不能被摘要拖死）。"""
    try:
        with get_conn() as conn:
            prev = conn.execute("SELECT upto_msg_id FROM group_summaries WHERE group_id=?"
                                " ORDER BY upto_msg_id DESC, id DESC LIMIT 1", (gid,)).fetchone()
            after = int(prev["upto_msg_id"]) if prev else 0
            r = conn.execute("SELECT COUNT(*) AS n, MAX(id) AS m FROM group_messages"
                             " WHERE group_id=? AND id>? AND revoked_at IS NULL",
                             (gid, after)).fetchone()
        if not r or int(r["n"] or 0) < STEP:
            return {"ok": False, "reason": "not_enough"}
        return build(gid, use_model=use_model)
    except Exception as e:      # pragma: no cover - 兜底
        return {"ok": False, "reason": f"error:{type(e).__name__}"}


def context_line(gid: int) -> str:
    s = latest(gid)
    return (s["text"] or "") if s else ""
