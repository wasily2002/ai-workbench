"""群聊里的 AI 员工（R52）。

对标用户给的那个视频：「我把 Codex 拉进了群聊，终于在聊天里用上 AI 了」。
这里不是做一个假的聊天框，而是让 AI 成员**真的是工作台上的那套能力**：

- 每个 AI 成员背后是一个 `ai_sessions` 会话（副驾的同一套技能规划 / 副作用确认 / 进化样本）；
- 人类说话里 `@名字` 才算点名；`@所有人`（或 `@AI`）点名全部 AI 成员；
- 没被点名的 AI **一句都不许多说**——群里最烦的就是机器人抢话；
- 每个 AI 成员可以挂不同的权重（R51 的会话级模型），在同一个群里让 1.5B 和 3B 各答一句做对比。

为什么要用「会话」而不是直接调 `ai_local.chat`：副驾的价值在工具（查文件、列世界、算力账本、
进楼、走路线…），裸模型只会聊天。群里 @ 它要能真去查、真去改，还得留下可回放的 action 记录。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timezone

from app import ai_copilot
from app.db import get_conn

_log = logging.getLogger(__name__)

MAX_CONTEXT = 12          # 每次给 AI 的群聊上下文条数（够接话，又不至于把 2048 ctx 撑爆）
HUE_POOL = (210, 265, 150, 20, 320, 95, 185, 40)

# R54：加人不是随便起个名，先选「它是干什么的、能碰哪些工具」。
# skills 为空 = 不设限（默认「AI 助手」那种什么都干）；给了就只认这几样，
# 问它职责外的事会被挡回去——群里最怕的就是每个 AI 都假装自己会。
PRESETS = [
    {"key": "assistant", "name": "AI 助手", "role": "什么都能问，工具全开",
     "skills": [], "hue": 265},
    {"key": "quote", "name": "报价助手", "role": "读报价单 / 图纸，把数量单价拎出来算总数",
     "skills": ["doc.read", "doc.resume", "file.read", "files.search", "compute.stats"], "hue": 20},
    {"key": "drawing", "name": "图纸小哥", "role": "找文件、读图纸与扫描件的尺寸标注",
     "skills": ["doc.read", "doc.resume", "file.read", "files.search"], "hue": 150},
    {"key": "coder", "name": "编码代理", "role": "改本机仓库的代码、跑命令、看 git 状态",
     "skills": ["code.edit", "shell.run", "git.status", "file.read", "files.search"], "hue": 210},
    {"key": "timekeeper", "name": "时间管家", "role": "报时间、算日期差",
     "skills": ["time.now"], "hue": 320},
    {"key": "guide", "name": "世界向导", "role": "查世界与建筑、走室内路线、进楼",
     "skills": ["workspace.overview", "world.list", "world.locate", "room.list", "room.route",
                "bldg.enter"], "hue": 95},
    {"key": "grid", "name": "算力调度", "role": "发算力任务单、看账本与积分",
     "skills": ["workspace.overview", "compute.stats", "compute.board"], "hue": 185},
]


def presets() -> list[dict]:
    return PRESETS


def _preset(key: str) -> dict | None:
    return next((p for p in PRESETS if p["key"] == key), None)


class GroupError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------- 群 ----------------

def create_group(name: str = "", topic: str = "", owner: str = "我", join_code: str = "") -> dict:
    name = (name or "").strip()[:40] or "新群"
    topic = (topic or "").strip()[:120]
    with get_conn() as conn:
        gid = conn.execute("INSERT INTO chat_groups(name, topic, join_code) VALUES (?,?,?)",
                           (name, topic, join_code or None)).lastrowid
        # 建群默认拉一个人类成员 + 一个 AI 员工：第一次点进来就能直接说话，不用先读文档
        me = conn.execute("INSERT INTO chat_members(group_id, kind, name, hue, rank) VALUES (?,?,?,?,?)",
                          (gid, "human", owner or "我", 210, "owner")).lastrowid
        conn.execute("UPDATE chat_groups SET owner_mid=? WHERE id=?", (me, gid))
        base = _preset("assistant") or {"role": "", "skills": []}
        _add_ai(conn, gid, "AI 助手", "", 265, base["role"], base["skills"])
        conn.commit()
    return group_detail(gid)


def _add_ai(conn, gid: int, name: str, model: str, hue: int,
            role: str = "", skills: list[str] | None = None) -> int:
    sid = conn.execute("INSERT INTO ai_sessions(title, model) VALUES (?,?)",
                       (f"群聊·{name}", model or None)).lastrowid
    mid = conn.execute(
        "INSERT INTO chat_members(group_id, kind, name, model, session_id, hue, role, skills)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (gid, "ai", name, model or None, sid, hue, role or None,
         json.dumps(skills or [], ensure_ascii=False))).lastrowid
    return mid


def list_groups(limit: int = 30, as_member: int | None = None) -> list[dict]:
    """联系人列表（微信那种）：除了群名，还要「最后一句说了什么 + 什么时候」，以及未读数。

    未读按「我读到哪」算：只看别人发的、没被撤回的；`@我` 单独再数一遍，
    这样列表上能区分「有 3 条消息」和「有人点你名」。
    """
    me_sub = ("(SELECT m2.id FROM chat_members m2 WHERE m2.group_id=g.id AND m2.kind='human'"
              " ORDER BY m2.id LIMIT 1)")
    last_sub = ("(SELECT COALESCE(m3.last_read_id,0) FROM chat_members m3 WHERE m3.group_id=g.id"
                " AND m3.kind='human' ORDER BY m3.id LIMIT 1)")
    unread_sql = (
        " (SELECT COUNT(*) FROM group_messages x WHERE x.group_id=g.id AND x.revoked_at IS NULL"
        "   AND x.id > COALESCE(" + last_sub + ",0)"
        "   AND (x.member_id IS NULL OR x.member_id <> COALESCE(" + me_sub + ",0))) AS unread,")
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT g.*, (SELECT COUNT(*) FROM chat_members m WHERE m.group_id=g.id) AS members,"
            " (SELECT COUNT(*) FROM group_messages x WHERE x.group_id=g.id) AS msgs,"
            + unread_sql +
            " (SELECT x.content FROM group_messages x WHERE x.group_id=g.id ORDER BY x.id DESC LIMIT 1) AS last,"
            " (SELECT x.created_at FROM group_messages x WHERE x.group_id=g.id ORDER BY x.id DESC LIMIT 1) AS last_at"
            " FROM chat_groups g ORDER BY g.updated_at DESC, g.id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["last"] = (d.get("last") or "").replace("\n", " ")[:40]
            d["unread"] = int(d.get("unread") or 0)
            d["at_me"] = 0
            if d["unread"]:
                u = unread(d["id"], as_member)
                d["at_me"] = u["at_me"]
            out.append(d)
    return out


def members(gid: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM chat_members WHERE group_id=? ORDER BY kind DESC, id",
                            (gid,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["skills"] = json.loads(d.get("skills") or "[]")
        except Exception:
            d["skills"] = []
        d["rank"] = d.get("rank") or ("owner" if d["kind"] == "human" else "member")
        out.append(d)
    return out


def group_detail(gid: int, around: int | None = None) -> dict:
    """`around` 给了就载入那条消息前后的一段历史（搜索点进来用），
    否则载入最近 300 条——以前是「最早 300 条」，群聊超过 300 条后新消息就刷不出来了。
    """
    with get_conn() as conn:
        g = conn.execute("SELECT * FROM chat_groups WHERE id=?", (gid,)).fetchone()
        if not g:
            raise GroupError("group_not_found")
        if around:
            lo = max(1, int(around) - 120)
            hi = int(around) + 180
            msgs = conn.execute(
                "SELECT m.*, b.name AS member_name, b.kind AS member_kind, b.hue AS hue"
                " FROM group_messages m LEFT JOIN chat_members b ON b.id=m.member_id"
                " WHERE m.group_id=? AND m.id BETWEEN ? AND ? ORDER BY m.id", (gid, lo, hi)).fetchall()
        else:
            msgs = conn.execute(
                "SELECT * FROM (SELECT m.*, b.name AS member_name, b.kind AS member_kind, b.hue AS hue"
                " FROM group_messages m LEFT JOIN chat_members b ON b.id=m.member_id"
                " WHERE m.group_id=? ORDER BY m.id DESC LIMIT 300) ORDER BY id", (gid,)).fetchall()
    out = []
    for r in msgs:
        d = dict(r)
        try:
            d["meta"] = json.loads(d.pop("meta_json") or "{}")
        except Exception:
            d["meta"] = {}
        try:
            d["media"] = json.loads(d.pop("media_json") or "{}") or None
        except Exception:
            d["media"] = None
        d["kind"] = d.get("kind") or "text"
        out.append(d)
    gd = dict(g)
    gd["owner_mid"] = gd.get("owner_mid")
    return {"group": gd, "members": members(gid), "messages": out}


def delete_group(gid: int) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone()
        if not row:
            raise GroupError("group_not_found")
        for r in conn.execute("SELECT session_id FROM chat_members WHERE group_id=? AND session_id IS NOT NULL",
                              (gid,)).fetchall():
            conn.execute("DELETE FROM ai_messages WHERE session_id=?", (r["session_id"],))
            conn.execute("DELETE FROM ai_actions WHERE session_id=?", (r["session_id"],))
            conn.execute("DELETE FROM ai_sessions WHERE id=?", (r["session_id"],))
        conn.execute("DELETE FROM group_messages WHERE group_id=?", (gid,))
        conn.execute("DELETE FROM chat_members WHERE group_id=?", (gid,))
        conn.execute("DELETE FROM chat_groups WHERE id=?", (gid,))
        conn.commit()
    return {"ok": True, "id": gid}


def add_member(gid: int, name: str, kind: str = "ai", model: str = "",
               preset: str = "", role: str = "", skills: list[str] | None = None) -> dict:
    """加人：可以按花名册挑一个角色（`preset`），也可以自己写职责和技能。

    `preset` 优先——从花名册点进来的，名字/职责/技能都按花名册走，用户改名字也不改职责；
    自己写的 `role`+`skills` 直接落库，skills 为空数组表示不设限。
    """
    name = (name or "").strip()[:24]
    p = _preset(preset) if preset else None
    if p:
        name = name or p["name"]
        role = role or p["role"]
        skills = p["skills"] if skills is None else skills
    if not name:
        raise GroupError("name_required")
    kind = "ai" if kind != "human" else "human"
    if kind == "ai" and model:
        if not ai_copilot_has_model(model):
            raise GroupError("model_not_found")
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise GroupError("group_not_found")
        used = {r["hue"] for r in conn.execute("SELECT hue FROM chat_members WHERE group_id=?",
                                               (gid,)).fetchall()}
        hue = (p or {}).get("hue") or next((h for h in HUE_POOL if h not in used),
                                          HUE_POOL[len(used) % len(HUE_POOL)])
        if kind == "ai":
            mid = _add_ai(conn, gid, name, model, hue, role, skills)
        else:
            mid = conn.execute("INSERT INTO chat_members(group_id, kind, name, hue) VALUES (?,?,?,?)",
                               (gid, "human", name, hue)).lastrowid
        conn.commit()
    return {"id": mid, "members": members(gid)}


def ai_copilot_has_model(name: str) -> bool:
    try:
        from app import ai_local
        return ai_local.resolve_model(name) is not None
    except Exception:
        return False


def _msg_event(gid: int, mid: int) -> dict | None:
    """把刚落库的那条读成「别人也能直接渲染」的形状，用于广播。"""
    with get_conn() as conn:
        r = conn.execute(
            "SELECT m.*, b.name AS member_name, b.kind AS member_kind, b.hue AS hue"
            " FROM group_messages m LEFT JOIN chat_members b ON b.id=m.member_id"
            " WHERE m.id=?", (mid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    try:
        d["meta"] = json.loads(d.pop("meta_json") or "{}")
    except Exception:
        d["meta"] = {}
    try:
        d["media"] = json.loads(d.pop("media_json") or "{}") or None
    except Exception:
        d["media"] = None
    d["kind"] = d.get("kind") or "text"
    return {"type": "message", "group_id": gid, "message": d}


def _broadcast(gid: int, gmid: int) -> None:
    from app import group_bus
    ev = _msg_event(gid, gmid)
    if ev:
        group_bus.publish(gid, ev)


def _insert_msg(conn, gid: int, member_id: int | None, role: str, content: str,
                kind: str = "text", media: dict | None = None, meta: dict | None = None) -> int:
    gmid = conn.execute(
        "INSERT INTO group_messages(group_id, member_id, role, content, kind, media_json, meta_json)"
        " VALUES (?,?,?,?,?,?,?)",
        (gid, member_id, role, content, kind or "text",
         json.dumps(media, ensure_ascii=False) if media else None,
         json.dumps(meta or {}, ensure_ascii=False))).lastrowid
    conn.execute("UPDATE chat_groups SET updated_at=datetime('now') WHERE id=?", (gid,))
    conn.commit()
    _broadcast(gid, gmid)
    return gmid


# ---------------- 群设置（R56） ----------------

def update_group(gid: int, name: str | None = None, topic: str | None = None,
                 notice: str | None = None) -> dict:
    """改群名 / 话题 / 公告。传 None 表示这一项不动。"""
    sets, args = [], []
    if name is not None:
        v = (name or "").strip()[:40]
        if not v:
            raise GroupError("name_required")
        sets.append("name=?"); args.append(v)
    if topic is not None:
        sets.append("topic=?"); args.append((topic or "").strip()[:120])
    if notice is not None:
        sets.append("notice=?"); args.append((notice or "").strip()[:2000])
    if not sets:
        raise GroupError("nothing_to_update")
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise GroupError("group_not_found")
        conn.execute(f"UPDATE chat_groups SET {', '.join(sets)}, updated_at=datetime('now') WHERE id=?",
                     (*args, gid))
        conn.commit()
    from app import group_bus
    group_bus.publish(gid, {"type": "group_updated", "group_id": gid})
    return group_detail(gid)


_RANKS = ("owner", "admin", "member")


def set_rank(gid: int, mid: int, rank: str) -> dict:
    """设管理员 / 收回（群主不能被改）。"""
    rank = (rank or "").strip()
    if rank not in _RANKS:
        raise GroupError("bad_rank")
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=?", (mid, gid)).fetchone()
        if not r:
            raise GroupError("member_not_found")
        g = conn.execute("SELECT owner_mid FROM chat_groups WHERE id=?", (gid,)).fetchone()
        if g and g["owner_mid"] and int(g["owner_mid"]) == int(mid):
            raise GroupError("owner_locked")
        conn.execute("UPDATE chat_members SET rank=? WHERE id=?", (rank, mid))
        conn.commit()
    from app import group_bus
    group_bus.publish(gid, {"type": "members", "group_id": gid, "members": members(gid)})
    return {"ok": True, "members": members(gid)}


def set_join_code(gid: int, code: str) -> dict:
    """设/清面对面口令。清空 = 关掉这个群的面对面入口。"""
    code = re.sub(r"\D", "", code or "")
    if code and len(code) != 4:
        raise GroupError("code_required")
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise GroupError("group_not_found")
        conn.execute("UPDATE chat_groups SET join_code=?, updated_at=datetime('now') WHERE id=?",
                     (code or None, gid))
        conn.commit()
    from app import group_bus
    group_bus.publish(gid, {"type": "group_updated", "group_id": gid})
    return {"ok": True, "join_code": code or None}


def join_by_code(code: str, name: str = "") -> dict:
    """面对面建群：输同样的 4 位数字就进同一个群；没有就直接建（你是群主）。

    数字只当「碰面口令」，不带身份信息，所以它只在几分钟内有意义——过期由调用方决定，
    这里不设有效期，避免当面建群时被时间卡住。
    """
    code = re.sub(r"\D", "", code or "")
    if len(code) != 4:
        raise GroupError("code_required")
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM chat_groups WHERE join_code=? ORDER BY id DESC LIMIT 1",
                           (code,)).fetchone()
    if row:
        gid = row["id"]
        base = (name or "").strip() or "我"
        with get_conn() as conn:
            used = {r["name"] for r in conn.execute("SELECT name FROM chat_members WHERE group_id=?",
                                                    (gid,)).fetchall()}
            nm, i = base, 2
            while nm in used:
                nm = f"{base}{i}"
                i += 1
            conn.execute("INSERT INTO chat_members(group_id, kind, name, hue, rank) VALUES (?,?,?,?,?)",
                         (gid, "human", nm, 210, "member"))
            conn.commit()
        from app import group_bus
        group_bus.publish(gid, {"type": "members", "group_id": gid, "members": members(gid)})
        return group_detail(gid)
    return create_group(f"面对面 {code}", "", owner=name or "我", join_code=code)


def revoke_message(gid: int, mid: int, by_member: int | None = None) -> dict:
    """撤回一条消息：本人 2 分钟内可撤，群主/管理员 2 小时内可撤（对方已经读过的对话也删不干净，
    所以留痕——气泡变成「XX 撤回了一条消息」，而不是凭空消失）。"""
    window_self, window_admin = 120, 7200
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM group_messages WHERE id=? AND group_id=?", (mid, gid)).fetchone()
        if not r:
            raise GroupError("message_not_found")
        if r["revoked_at"]:
            return {"ok": True, "already": True, "message_id": mid}
        actor = by_member
        if actor is None:
            row = conn.execute("SELECT id FROM chat_members WHERE group_id=? AND kind='human'"
                               " ORDER BY id LIMIT 1", (gid,)).fetchone()
            actor = row["id"] if row else None
        me = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=?", (actor, gid)).fetchone()
        g_row = conn.execute("SELECT owner_mid FROM chat_groups WHERE id=?", (gid,)).fetchone()
        owner_mid = g_row["owner_mid"] if g_row else None
        rank = (me["rank"] if me else None) or (
            "owner" if owner_mid and int(owner_mid) == int(actor or 0) else "member")
        author = r["member_id"] is not None and int(r["member_id"]) == int(actor or 0)
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(r["created_at"])).total_seconds()
        except Exception:
            age = 0
        if author:
            if age > window_self and rank not in ("owner", "admin"):
                raise GroupError("revoke_too_late")
        elif rank in ("owner", "admin"):
            if age > window_admin:
                raise GroupError("revoke_too_late")
        else:
            raise GroupError("not_allowed")
        conn.execute("UPDATE group_messages SET revoked_at=?, revoked_by=? WHERE id=?",
                     (_now(), actor, mid))
        conn.execute("UPDATE chat_groups SET updated_at=datetime('now') WHERE id=?", (gid,))
        conn.commit()
    _broadcast(gid, mid)
    return {"ok": True, "message_id": mid, "by": actor}


def mark_read(gid: int, mid: int | None = None, as_member: int | None = None) -> dict:
    """把「读到哪」往前推。读到的位置只进不退，否则历史消息会重新变未读。"""
    with get_conn() as conn:
        if as_member is None:
            row = conn.execute("SELECT id FROM chat_members WHERE group_id=? AND kind='human'"
                               " ORDER BY id LIMIT 1", (gid,)).fetchone()
            as_member = row["id"] if row else None
        if not as_member:
            raise GroupError("member_not_found")
        if mid is None:
            row = conn.execute("SELECT MAX(id) AS m FROM group_messages WHERE group_id=?",
                               (gid,)).fetchone()
            mid = (row["m"] if row else 0) or 0
        conn.execute("UPDATE chat_members SET last_read_id=MAX(COALESCE(last_read_id,0), ?) WHERE id=?",
                     (int(mid), as_member))
        conn.commit()
    return {"ok": True, "last_read_id": int(mid)}


def unread(gid: int, as_member: int | None = None) -> dict:
    with get_conn() as conn:
        if as_member is None:
            row = conn.execute("SELECT id FROM chat_members WHERE group_id=? AND kind='human'"
                               " ORDER BY id LIMIT 1", (gid,)).fetchone()
            as_member = row["id"] if row else None
        if not as_member:
            return {"unread": 0, "at_me": 0}
        me = conn.execute("SELECT * FROM chat_members WHERE id=?", (as_member,)).fetchone()
        last = (me["last_read_id"] if me else 0) or 0
        rows = conn.execute("SELECT member_id, content FROM group_messages WHERE group_id=? AND id>?"
                            " AND revoked_at IS NULL", (gid, last)).fetchall()
    mine = me["name"] if me else "我"
    n = 0
    at = 0
    for r in rows:
        if r["member_id"] is not None and int(r["member_id"]) == int(as_member):
            continue
        n += 1
        if f"@{mine}" in (r["content"] or ""):
            at += 1
    return {"unread": n, "at_me": at}


def remove_member(gid: int, mid: int) -> dict:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=?", (mid, gid)).fetchone()
        if not r:
            raise GroupError("member_not_found")
        if r["session_id"]:
            conn.execute("DELETE FROM ai_messages WHERE session_id=?", (r["session_id"],))
            conn.execute("DELETE FROM ai_actions WHERE session_id=?", (r["session_id"],))
            conn.execute("DELETE FROM ai_sessions WHERE id=?", (r["session_id"],))
        conn.execute("DELETE FROM chat_members WHERE id=?", (mid,))
        conn.commit()
    return {"ok": True, "members": members(gid)}


# ---------------- 消息 ----------------

_AT = re.compile(r"@([^\s@，。,.!?？:：]{1,24})")


def _ai_members(gid: int) -> list[dict]:
    return [m for m in members(gid) if m["kind"] == "ai"]


_ALL_ALIASES = ("所有人", "全体", "all", "大家")


def mentions(text: str, ais: list[dict]) -> list[dict]:
    """谁被点名了。

    `@所有人`/`@全体` 才算「全部 AI 成员」。**不把 `@AI` 当全体**：
    默认成员本来就叫「AI 助手」，把 @AI 解释成全体会让每次点名都变成全员刷屏。
    先按成员名匹配（允许只打一部分，群里没人会打全名），匹配不到才看全体别名。
    """
    names = [m.group(1) for m in _AT.finditer(text or "")]
    if not names:
        return []
    hit = []
    for a in ais:
        low = (a["name"] or "").lower()
        if any(n.lower() == low or n.lower() in low or low in n.lower() for n in names):
            hit.append(a)
    if hit:
        return hit
    if any(n.lower() in _ALL_ALIASES for n in names):
        return list(ais)
    return []


def _context(gid: int, limit: int = MAX_CONTEXT) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT m.role, m.content, m.member_id, b.name AS who FROM group_messages m"
            " LEFT JOIN chat_members b ON b.id=m.member_id WHERE m.group_id=?"
            " AND m.revoked_at IS NULL"
            " ORDER BY m.id DESC LIMIT ?", (gid, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def _prompt(member: dict, text: str, ctx: list[dict], gid: int | None = None) -> str:
    lines = []
    for c in ctx:
        who = "我" if c["role"] == "human" else (c.get("who") or "AI")
        lines.append(f"{who}：{(c['content'] or '')[:220]}")
    body = "\n".join(lines)
    role = (member.get("role") or "").strip()
    persona = (member.get("persona") or "").strip()
    whoami = f"你在群里的名字是「{member['name']}」"
    if role:
        whoami += f"，你在群里的职责是：{role}"
    if persona:
        whoami += f"。另外记住你自己的设定：{persona}"
    east = ""
    if gid:
        try:
            from app import group_summary
            east = group_summary.context_line(gid)
        except Exception:
            east = ""
    head = ("（这是工作台的群聊。" + whoami + "。"
            "只有被 @ 到时才开口，回答要像同事在群里说话：先说结论，别客套。）")
    if east:
        head += "\n更早的群聊纪要（已经聊过的，不要重复问）：" + east
    return head + f"\n群聊最近几条：\n{body}\n\n现在被点名的问题是：{text}"


def post_message(gid: int, text: str, as_member: int | None = None,
                 kind: str = "text", media: dict | None = None) -> dict:
    """存一条人类消息，然后让被 @ 的 AI 依次回答。返回 {message, replies}。"""
    text = (text or "").strip()
    if not text and kind == "text":
        raise GroupError("text_required")
    ais = _ai_members(gid)
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise GroupError("group_not_found")
        if as_member is None:
            row = conn.execute("SELECT id FROM chat_members WHERE group_id=? AND kind='human'"
                               " ORDER BY id LIMIT 1", (gid,)).fetchone()
            as_member = row["id"] if row else None
        mid = _insert_msg(conn, gid, as_member, "human", text, kind, media)
        conn.execute("UPDATE chat_groups SET updated_at=datetime('now') WHERE id=?", (gid,))
        conn.commit()

    ctx = _context(gid)
    replies = []
    said: dict[str, str] = {}          # 与流式路径同一套去重：同一句内容只说一次
    for a in mentions(text, ais):
        r = _ask(a, text, ctx, gid, said=said)
        if r is not None:
            replies.append(r)
    _kick_summary(gid)
    return {"message": {"id": mid, "role": "human", "content": text, "member_id": as_member,
                        "kind": kind, "media": media},
            "replies": replies, "members": members(gid)}


def _ask(member: dict, text: str, ctx: list[dict], gid: int,
         said: dict | None = None) -> dict | None:
    """让一个 AI 成员回答一句。任何异常都变成群里的一句人话，不让整条消息失败。

    `said`：本轮已说过的内容 → 谁说的。命中同样的内容就**整条不发**并返回 None——
    被 @所有人 时几个成员拿到同一段兜底模板，一条条贴进群就是刷屏。
    """
    from app import ai_copilot as cp
    sid = member.get("session_id")
    if not sid:
        return {"ok": False, "member_id": member["id"], "name": member["name"],
                "content": "（这个成员背后没有会话，删掉重拉一次）"}
    prompt = _prompt(member, text, ctx, gid)
    try:
        reply = cp.respond(int(sid), prompt, deep=bool(member.get("model")), route_text=text)
        content = (reply.get("content") or "").strip()
        meta = reply.get("meta") or {}
    except Exception as e:
        content = f"（我这会儿没法回答：{type(e).__name__}: {e}）"
        meta = {"error": str(e)}
    if not content:
        content = "（没想出内容）"
    # 副驾会在回答尾部挂「（本机 xxx.gguf，9505 ms）」——那是面板信息，群里刷出来像机器味
    content = re.sub(r"\n*（本机 [^）]*）\s*$", "", content).strip() or content
    if said is not None:
        key = re.sub(r"\s+", "", content)
        if key:
            who = said.get(key)
            if who:
                _log.info("群 %s 本轮去重（非流式）：%s 与 %s 内容相同，已静默", gid, member["name"], who)
                return None
            said[key] = member["name"]
    with get_conn() as conn:
        gmid = _insert_msg(conn, gid, member["id"], "ai", content, meta=meta)
    return {"ok": True, "id": gmid, "member_id": member["id"], "name": member["name"],
            "content": content, "meta": meta}


def set_member_model(gid: int, mid: int, model: str) -> dict:
    """换某个 AI 成员的权重（群里做「同一个问题，两个模型各答一句」的对比）。"""
    name = (model or "").strip()
    if name and not ai_copilot_has_model(name):
        raise GroupError("model_not_found")
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=? AND kind='ai'",
                         (mid, gid)).fetchone()
        if not r:
            raise GroupError("member_not_found")
        conn.execute("UPDATE chat_members SET model=? WHERE id=?", (name or None, mid))
        if r["session_id"]:
            conn.execute("UPDATE ai_sessions SET model=? WHERE id=?", (name or None, r["session_id"]))
        conn.commit()
    return {"ok": True, "members": members(gid)}

def member_profile(gid: int, mid: int) -> dict:
    """成员的「设置」面板要用的全部材料：当前值 + 可选模型 + 可选技能。"""
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=?", (mid, gid)).fetchone()
    if not r:
        raise GroupError("member_not_found")
    d = dict(r)
    try:
        d["skills"] = json.loads(d.get("skills") or "[]")
    except Exception:
        d["skills"] = []
    d["role"] = d.get("role") or ""
    d["persona"] = d.get("persona") or ""
    # 没单独设过就显示默认值，面板上不至于空着
    d["temperature"] = 0.3 if d.get("temperature") is None else float(d["temperature"])
    d["max_tokens"] = 160 if not d.get("max_tokens") else int(d["max_tokens"])
    models = []
    try:
        from app import ai_local
        models = [{"name": m["name"], "gb": m.get("gb")} for m in ai_local.list_models()]
    except Exception:
        models = []
    catalog = []
    try:
        from app.ai_copilot import SKILLS
        catalog = [{"key": k, "desc": (v.get("desc") or "")[:40],
                    "side_effect": bool(v.get("side_effect"))}
                   for k, v in sorted(SKILLS.items())]
    except Exception:
        catalog = []
    return {"member": d, "models": models, "skills": catalog}


def set_member_profile(gid: int, mid: int, body: dict) -> dict:
    """改一个成员的全部设置：名字、岗位、技能、模型、人设、温度、长度。

    「技能」是权限墙（R54）：给了几样它就只能碰几样，空数组＝不设限；
    「人设」是风格，不参与权限判断；温度/长度只影响它自己这一次回答。
    """
    b = body or {}
    sets, args = [], []

    if "name" in b:
        name = (b.get("name") or "").strip()[:24]
        if not name:
            raise GroupError("name_required")
        sets.append("name=?"); args.append(name)
    if "role" in b:
        sets.append("role=?"); args.append((b.get("role") or "").strip()[:200] or None)
    if "persona" in b:
        sets.append("persona=?"); args.append((b.get("persona") or "").strip()[:600] or None)
    if "skills" in b:
        sk = b.get("skills")
        if isinstance(sk, str):
            sk = [s.strip() for s in sk.replace(",", " ").split() if s.strip()]
        if not isinstance(sk, list):
            raise GroupError("bad_skills")
        sets.append("skills=?"); args.append(json.dumps([str(s)[:40] for s in sk][:30], ensure_ascii=False))
    if "model" in b:
        name = (b.get("model") or "").strip()
        if name and not ai_copilot_has_model(name):
            raise GroupError("model_not_found")
        sets.append("model=?"); args.append(name or None)
    if "temperature" in b:
        try:
            t = float(b.get("temperature"))
        except (TypeError, ValueError):
            raise GroupError("bad_temperature")
        if not (0.0 <= t <= 1.5):
            raise GroupError("bad_temperature")
        sets.append("temperature=?"); args.append(t)
    if "max_tokens" in b:
        try:
            n = int(b.get("max_tokens"))
        except (TypeError, ValueError):
            raise GroupError("bad_max_tokens")
        if not (32 <= n <= 2048):
            raise GroupError("bad_max_tokens")
        sets.append("max_tokens=?"); args.append(n)

    if not sets:
        raise GroupError("nothing_to_update")
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=? AND kind='ai'",
                         (mid, gid)).fetchone()
        if not r:
            raise GroupError("member_not_found")
        conn.execute("UPDATE chat_members SET " + ", ".join(sets) + " WHERE id=?", args + [mid])
        if "model" in b and r["session_id"]:
            conn.execute("UPDATE ai_sessions SET model=? WHERE id=?",
                         ((b.get("model") or "").strip() or None, r["session_id"]))
        conn.commit()
    _broadcast(gid, 0)
    return {"ok": True, "member": member_profile(gid, mid)["member"]}


# ---------------- 流式（R53） ----------------

def open_message(gid: int, text: str, as_member: int | None = None,
                 kind: str = "text", media: dict | None = None,
                 task_id: int | None = None, dry: bool = False) -> dict:
    """只把这一句落库，并算清谁被点名。流式端点与普通端点共用这一段。

    R59：带 `task_id` 时，这句人类问题会进该任务卡的时间线（`ask` 事件）——
    卡片因此知道「有人已经在为它说话了」，不用谁手工点「开始」。

    `dry=True` 只校验不落库：`/stream` 端点先校验一次（非法就 400、不开流），
    真正落库留给 `post_stream`——否则一条消息会落两遍（R53 起就存在的重复消息 bug）。
    """
    text = (text or "").strip()
    if not text and kind == "text":
        raise GroupError("text_required")
    ais = _ai_members(gid)
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chat_groups WHERE id=?", (gid,)).fetchone():
            raise GroupError("group_not_found")
        if as_member is None:
            row = conn.execute("SELECT id FROM chat_members WHERE group_id=? AND kind='human'"
                               " ORDER BY id LIMIT 1", (gid,)).fetchone()
            as_member = row["id"] if row else None
        if dry:
            return {"id": None, "role": "human", "content": text, "member_id": as_member,
                    "kind": kind, "media": media, "task_id": task_id,
                    "targets": mentions(text, ais), "members": members(gid)}
        mid = _insert_msg(conn, gid, as_member, "human", text, kind, media,
                          {"task_id": task_id} if task_id else None)
    if task_id:
        from app import group_task
        try:
            group_task.link_message(gid, task_id, mid, "ask", text, as_member)
        except GroupError:
            pass
    return {"id": mid, "role": "human", "content": text, "member_id": as_member,
            "kind": kind, "media": media, "task_id": task_id,
            "targets": mentions(text, ais), "members": members(gid)}


def post_stream(gid: int, text: str, as_member: int | None = None, parallel: bool = True,
                task_id: int | None = None):
    """流式发一条：人类消息 → 被 @ 的 AI「边想边说」。

    视频里那个体验的关键不是「能答」，而是**看得到它在动**：先出计划、再出工具结果、
    再逐字吐回答；要动文件/跑命令的那一步停下来等一句确认。这里把这些都变成事件。

    R55：被 @ 到两个以上成员时**并行**跑（各占一个线程，事件带 member_id 交错吐出来），
    而不是排队等前一个人说完。前端按 member_id 分气泡，所以交错是安全的；
    只有一个成员时走同一条路径也等价于原来的串行。
    """
    op = open_message(gid, text, as_member, task_id=task_id)
    yield {"type": "human", "message": {k: op[k] for k in ("id", "role", "content", "member_id")},
           "members": op["members"]}
    ctx = _context(gid)
    targets = list(op["targets"])
    if not targets:
        yield {"type": "done"}
        return
    for a in targets:
        yield {"type": "start", "member_id": a["id"], "name": a["name"], "hue": a["hue"]}
    if not parallel or len(targets) == 1:
        for a in targets:
            for ev in _ask_events(a, text, ctx, gid, confirm=False, task_id=task_id):
                yield ev
            yield {"type": "end", "member_id": a["id"]}
        _kick_summary(gid)
        yield {"type": "done"}
        return
    for ev in _parallel_events(targets, text, ctx, gid, task_id=task_id):
        yield ev
    _kick_summary(gid)
    yield {"type": "done"}


def _kick_summary(gid: int) -> None:
    """攒够了一定条数就在后台压一段纪要，不挡聊天。"""
    def run():
        try:
            from app import group_summary
            group_summary.maybe(gid)
        except Exception:
            pass

    threading.Thread(target=run, daemon=True).start()


def _parallel_events(targets: list[dict], text: str, ctx: list[dict], gid: int,
                    task_id: int | None = None):
    """多成员并行：每个成员一个线程，各自的事件丢进同一个队列，主线程按到达顺序吐。"""
    import queue as _q
    import threading

    q: "_q.Queue" = _q.Queue()
    done_token = object()
    said: dict[str, str] = {}          # 本轮已说过的内容 → 谁说的（跨线程共享，带锁）
    lock = threading.Lock()

    def worker(member: dict) -> None:
        try:
            for ev in _ask_events(member, text, ctx, gid, confirm=False, task_id=task_id,
                                  said=said, lock=lock):
                q.put(ev)
        except Exception as e:                     # 兜底：一个成员崩了不许拖死整轮
            q.put({"type": "delta", "member_id": member["id"],
                   "text": f"（我这会儿没法回答：{type(e).__name__}: {e}）"})
        finally:
            q.put({"type": "end", "member_id": member["id"]})
            q.put(done_token)

    for a in targets:
        threading.Thread(target=worker, args=(a,), daemon=True).start()
    left = len(targets)
    while left:
        ev = q.get()
        if ev is done_token:
            left -= 1
            continue
        yield ev


def _ask_events(member: dict, text: str, ctx: list[dict], gid: int, confirm: bool = False,
                task_id: int | None = None, said: dict | None = None, lock=None):
    """把一个 AI 成员的一轮事件翻译成群聊事件，并在结束时把它落成群消息。"""
    from app import ai_copilot as cp
    sid = member.get("session_id")
    mid = member["id"]
    if not sid:
        content = "（这个成员背后没有会话，删掉重拉一次）"
        yield {"type": "delta", "member_id": mid, "text": content}
        yield {"type": "msg", "member_id": mid, "name": member["name"], "content": content}
        return
    prompt = _prompt(member, text, ctx, gid)
    allow = member.get("skills") or None      # 空 = 不设限；给了就只认这几样
    acc: list[str] = []
    meta: dict = {}
    pending: dict | None = None
    try:
        for ev in cp.respond_events(int(sid), prompt, deep=bool(member.get("model")),
                                    confirm=confirm, route_text=text, allow_tools=allow,
                                    temperature=member.get("temperature"),
                                    max_tokens=member.get("max_tokens")):
            t = ev.get("type")
            if t == "delta":
                acc.append(ev.get("text") or "")
                yield {"type": "delta", "member_id": mid, "text": ev.get("text") or ""}
            elif t == "plan":
                yield {"type": "plan", "member_id": mid, "calls": ev.get("calls") or [],
                       "source": ev.get("source")}
            elif t == "tool":
                item = {k: ev.get(k) for k in ("tool", "ok", "ms", "text", "card")}
                yield {"type": "tool", "member_id": mid, **item}
            elif t == "blocked":
                # 岗位墙挡住了：这不是错误，是「这不是我管的活」，要如实回给群里
                yield {"type": "blocked", "member_id": mid, "blocked": ev.get("blocked") or [],
                       "allow": ev.get("allow") or []}
            elif t == "pending":
                pending = {"calls": ev.get("calls") or [], "confirm_token": ev.get("confirm_token")}
                yield {"type": "pending", "member_id": mid, **pending}
            elif t == "done":
                meta = (ev.get("reply") or {}).get("meta") or {}
                if not acc:
                    acc.append((ev.get("reply") or {}).get("content") or "")
    except Exception as e:
        acc.append(f"（我这会儿没法回答：{type(e).__name__}: {e}）")
        meta = {"error": f"{type(e).__name__}: {e}"}

    content = "".join(acc)
    content = re.sub(r"\n*（本机 [^）]*）\s*$", "", content).strip() or "（没想出内容）"
    # R94：同一轮里多个成员拿到的是同一段话（典型是「没命中技能」时的兜底回答），
    # 一条条重复贴进群里等于四个人同时答非所问。这里按内容去重：**后来者整条不发**
    # （不是发一句「同上」占版面），群里看起来就是「只有一个同事接了这个话」。
    if said is not None:
        key = re.sub(r"\s+", "", content)
        if key:
            try:
                if lock is not None:
                    lock.acquire()
                try:
                    who = said.get(key)
                    if who is None:
                        said[key] = member["name"]
                finally:
                    if lock is not None:
                        lock.release()
            except Exception:
                who = None
            if who:
                _log.info("群 %s 本轮去重：%s 与 %s 内容相同，已静默", gid, member["name"], who)
                return
    gmid = _save_group_msg(gid, mid, content, meta)
    if task_id:
        from app import group_task
        try:
            group_task.link_message(gid, task_id, gmid, "reply", content[:200], mid)
        except GroupError:
            pass
    yield {"type": "msg", "id": gmid, "member_id": mid, "name": member["name"],
           "content": content, "meta": meta, "pending": pending}


def _save_group_msg(gid: int, mid: int, content: str, meta: dict) -> int:
    with get_conn() as conn:
        gmid = _insert_msg(conn, gid, mid, "ai", content, meta=meta or {})
    return gmid


def confirm_member(gid: int, mid: int) -> dict:
    """人类点了「确认执行」：拿这个成员上一条待确认的消息，带 confirm=True 重跑一遍。

    为什么重跑而不是「存一个令牌再执行」：群里的话是可以被改的，重放上一句比放行一个
    可能已经过期的令牌更安全——权限是「这一句话」，不是「以后都行」。
    """
    with get_conn() as conn:
        m = conn.execute("SELECT * FROM chat_members WHERE id=? AND group_id=? AND kind='ai'",
                         (mid, gid)).fetchone()
        if not m:
            raise GroupError("member_not_found")
        rows = conn.execute("SELECT * FROM group_messages WHERE group_id=? AND role='human'"
                            " ORDER BY id DESC LIMIT 12", (gid,)).fetchall()
    text = ""
    # rows 是倒序取的：第一条命中就是「最近一次 @ 它」的那句
    for r in rows:
        if mid in [x["id"] for x in mentions(r["content"] or "", [dict(m)])]:
            text = r["content"] or ""
            break
    # 只在「它确实停在待确认」时才放行：不然连点两下确认会把上一条命令再跑一遍
    with get_conn() as conn:
        last = conn.execute("SELECT meta_json FROM group_messages WHERE group_id=? AND member_id=? "
                            "AND role='ai' ORDER BY id DESC LIMIT 1", (gid, mid)).fetchone()
    try:
        meta = json.loads((last or {})["meta_json"] or "{}")
    except Exception:
        meta = {}
    if not meta.get("needs_confirm"):
        raise GroupError("nothing_pending")
    if not text:
        raise GroupError("text_required")
    ctx = _context(gid)
    events = list(_ask_events(dict(m), text, ctx, gid, confirm=True))
    msg = next((e for e in events if e["type"] == "msg"), None)
    return {"ok": True, "message": msg, "events": events}

