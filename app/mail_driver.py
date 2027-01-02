"""R248：邮箱驱动对话 —— 让「对话」就是「往来邮件」。

设计取舍（为什么不是再做一个聊天库）
----------------------------------
1. **一封邮件就是一条对话消息**，会话只存索引与状态，正文永远指向 `mail_msgs.id`。
   好处：能导出 eml、能给第三方转发、能上链存证，且删掉旁挂的 AI 会话也不丢对话。
2. **AI 的回复真的从你的邮箱发出去**（走 SMTP，落「已发送」），不是只在页面里显示一段话。
   对方（客户、同事、另一个 AI 工作台）收到的就是一封普通邮件。
3. **什么时候才自动回**：默认只认主题里带 `[WB]` 的邮件（tag 模式），外加一个白名单模式。
   默认不自动回私人邮件 —— 自动回复写错一句话的代价，比漏回一封大得多。
4. **轮数上限**：同一会话 AI 最多回 `max_turns` 轮，防两个机器人互相回信停不下来。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from app.db import get_conn

SETTING_KEY = "mail.driver"

DEFAULTS = {
    "enabled": False,
    "allow_mode": "tag",        # tag 只认主题标记 / whitelist 只认同白名单 / all 全部（不推荐）
    "subject_tag": "[WB]",
    "allow_list": [],
    "auto_reply": True,
    "reply_quoted": True,
    "interval_sec": 120,
    "max_turns": 6,
    "signature": "（此回复由 AI 工作台自动发出，直接回这封邮件即可继续对话）",
}

_QUOTE_HEAD = "----- 原始邮件 -----"


# ---------------------------------------------------------------- 配置
def cfg() -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (SETTING_KEY,)).fetchone()
    out = dict(DEFAULTS)
    if row and row[0]:
        try:
            out.update(json.loads(row[0]))
        except Exception:
            pass
    return out


def save_cfg(body: dict) -> dict:
    cur = cfg()
    for k in DEFAULTS:
        if k not in body:
            continue
        v = body[k]
        if k in ("enabled", "auto_reply", "reply_quoted"):
            cur[k] = bool(v)
        elif k == "interval_sec":
            try:
                cur[k] = max(15, min(86400, int(v)))
            except Exception:
                continue
        elif k == "max_turns":
            try:
                cur[k] = max(1, min(50, int(v)))
            except Exception:
                continue
        elif k == "allow_mode":
            cur[k] = v if v in ("tag", "whitelist", "all") else "tag"
        elif k == "allow_list":
            if isinstance(v, str):
                v = [x.strip().lower() for x in re.split(r"[,;\s]+", v) if x.strip()]
            cur[k] = [str(x).strip().lower() for x in (v or []) if str(x).strip()]
        else:
            cur[k] = str(v)
    with get_conn() as conn:
        conn.execute("INSERT INTO settings(key,value) VALUES (?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (SETTING_KEY, json.dumps(cur, ensure_ascii=False)))
        conn.commit()
    return cur


# ---------------------------------------------------------------- 归一
def thread_key(subject: str, tag: str = "") -> str:
    s = (subject or "").strip()
    if tag:
        s = re.sub(re.escape(tag), " ", s, flags=re.I)
    s = re.sub(r"(?i)^\s*((re|fw|fwd|回复|转发)\s*[:：]\s*)+", "", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s or "(无主题)"


def should_drive(peer: str, subject: str, c: dict | None = None) -> tuple[bool, str]:
    """是否该让 AI 回这封信。返回 (是否驱动, 原因)。"""
    c = c or cfg()
    if not c.get("enabled"):
        return False, "驱动未开启"
    mode = c.get("allow_mode") or "tag"
    if mode == "all":
        return True, "全部来信"
    if mode == "whitelist":
        lst = [x.lower() for x in (c.get("allow_list") or [])]
        if not lst:
            return False, "白名单为空"
        return ((peer or "").lower() in lst), ("白名单命中" if (peer or "").lower() in lst else "不在白名单")
    tag = c.get("subject_tag") or "[WB]"
    return (tag.lower() in (subject or "").lower()), ("主题带标记" if tag.lower() in (subject or "").lower()
                                                      else f"主题未带 {tag}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- 会话归集
def _peer_of(row) -> tuple[str, str]:
    return (row["from_addr"] or "").lower(), (row["from_name"] or "")


def ensure_conv(conn, row, c: dict | None = None) -> int:
    """把一封 mail_msgs 行归到会话（收到=in，已发送=out），返回 conv_id。"""
    c = c or cfg()
    direction = "out" if (row["folder"] == "sent") else "in"
    if direction == "out":
        peer, name = (row["to_addrs"] or "").split(",")[0].strip().lower(), ""
    else:
        peer, name = _peer_of(row)
    key = thread_key(row["subject"], c.get("subject_tag") or "")
    existing = conn.execute(
        "SELECT * FROM mail_convs WHERE thread_key=? AND (peer_addr=? OR peer_addr='')",
        (key, peer)).fetchone()
    if not existing:
        existing = conn.execute("SELECT * FROM mail_convs WHERE account_id=? AND thread_key=?",
                                (row["account_id"] or 0, key)).fetchone()
    if existing:
        conv_id = existing["id"]
        if direction == "in":
            conn.execute(
                "UPDATE mail_convs SET peer_addr=CASE WHEN peer_addr='' THEN ? ELSE peer_addr END, "
                "peer_name=CASE WHEN peer_name='' THEN ? ELSE peer_name END, "
                "last_in_at=?, last_msg_id=?, status=CASE WHEN status='closed' THEN 'open' ELSE status END "
                "WHERE id=?", (peer, name, row["sent_at"] or _now(), row["id"], conv_id))
        else:
            conn.execute("UPDATE mail_convs SET last_out_at=?, last_msg_id=? WHERE id=?",
                         (row["sent_at"] or _now(), row["id"], conv_id))
    else:
        conv_id = conn.execute(
            """INSERT INTO mail_convs(account_id,peer_addr,peer_name,subject,thread_key,
                 last_in_at,last_out_at,last_msg_id,status,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (row["account_id"] or 0, peer, name, row["subject"] or "", key,
             row["sent_at"] if direction == "in" else None,
             row["sent_at"] if direction == "out" else None,
             row["id"], "open", _now())).lastrowid
    conn.execute("INSERT OR IGNORE INTO mail_conv_msgs(conv_id,msg_id,direction) VALUES (?,?,?)",
                 (conv_id, row["id"], direction))
    return conv_id


def ingest(account_id: int = 0, limit: int = 200) -> dict:
    """把还没归会话的邮件归进去。幂等：重复跑不会再建会话。"""
    c = cfg()
    sql = ("SELECT m.* FROM mail_msgs m LEFT JOIN mail_conv_msgs cm ON cm.msg_id=m.id "
           "WHERE cm.id IS NULL AND m.deleted_at IS NULL")
    args: list = []
    if account_id:
        sql += " AND m.account_id=?"
        args.append(account_id)
    sql += " ORDER BY m.id DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as conn:
        rows = conn.execute(sql, args).fetchall()
        n_conv = 0
        for row in rows:
            before = conn.execute("SELECT COUNT(*) FROM mail_convs").fetchone()[0]
            ensure_conv(conn, row, c)
            if conn.execute("SELECT COUNT(*) FROM mail_convs").fetchone()[0] > before:
                n_conv += 1
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM mail_convs").fetchone()[0]
    return {"ok": True, "ingested": len(rows), "new_convs": n_conv, "convs": total}


# ---------------------------------------------------------------- 读
def _rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def list_convs(limit: int = 50, status: str = "") -> dict:
    c = cfg()
    sql = """SELECT cv.*, (SELECT COUNT(*) FROM mail_conv_msgs x WHERE x.conv_id=cv.id) AS msgs,
                    (SELECT COUNT(*) FROM mail_conv_msgs x WHERE x.conv_id=cv.id AND x.direction='in') AS ins,
                    (SELECT COUNT(*) FROM mail_conv_msgs x WHERE x.conv_id=cv.id AND x.by_ai=1) AS ai_turns
             FROM mail_convs cv WHERE 1=1"""
    args: list = []
    if status:
        sql += " AND cv.status=?"
        args.append(status)
    sql += " ORDER BY COALESCE(cv.last_msg_id, 0) DESC LIMIT ?"
    args.append(int(limit))
    with get_conn() as conn:
        items = _rows(conn, sql, args)
        last = {}
        for it in items:
            m = conn.execute("SELECT snippet, from_addr, sent_at FROM mail_msgs WHERE id=?",
                             (it["last_msg_id"],)).fetchone()
            if m:
                last[it["id"]] = dict(m)
    for it in items:
        m = last.get(it["id"]) or {}
        it["last_snippet"] = (m.get("snippet") or "")[:160]
        it["drive"], it["drive_reason"] = should_drive(it["peer_addr"], it["subject"], c)
        it["cfg_enabled"] = bool(c.get("enabled"))
    return {"items": items, "cfg": c}


def detail(conv_id: int) -> dict:
    c = cfg()
    with get_conn() as conn:
        cv = conn.execute("SELECT * FROM mail_convs WHERE id=?", (conv_id,)).fetchone()
        if not cv:
            return {"ok": False, "error": "会话不存在"}
        msgs = _rows(conn, """SELECT m.id, m.subject, m.from_addr, m.from_name, m.to_addrs, m.sent_at,
                                     m.body_text, m.has_att, cm.direction, cm.by_ai
                              FROM mail_conv_msgs cm JOIN mail_msgs m ON m.id=cm.msg_id
                              WHERE cm.conv_id=? ORDER BY COALESCE(m.sent_at, m.fetched_at), m.id""",
                     (conv_id,))
        sess = None
        if cv["ai_session_id"]:
            sess = conn.execute("SELECT id,title,model FROM ai_sessions WHERE id=?",
                                (cv["ai_session_id"],)).fetchone()
    out = dict(cv)
    out["messages"] = msgs
    out["ai_session"] = dict(sess) if sess else None
    out["drive"], out["drive_reason"] = should_drive(cv["peer_addr"], cv["subject"], c)
    return out


# ---------------------------------------------------------------- 回信
def _quote(text: str, cap: int = 1200) -> str:
    body = (text or "").strip()
    if len(body) > cap:
        body = body[:cap] + "\n…（原文过长，已截断）"
    return "\n".join("> " + ln for ln in body.splitlines())


def reply(conv_id: int, text: str, by_ai: bool = False, to_override: str = "") -> dict:
    """真发一封回信（SMTP），并把发送副本写进「已发送」与会话。"""
    from app.mail_api import _acct, _smtp_send

    c = cfg()
    with get_conn() as conn:
        cv = conn.execute("SELECT * FROM mail_convs WHERE id=?", (conv_id,)).fetchone()
        if not cv:
            return {"ok": False, "error": "会话不存在"}
        cv = dict(cv)
        last_in = conn.execute(
            """SELECT m.* FROM mail_conv_msgs cm JOIN mail_msgs m ON m.id=cm.msg_id
               WHERE cm.conv_id=? AND cm.direction='in' ORDER BY m.id DESC LIMIT 1""",
            (conv_id,)).fetchone()
    to = (to_override or cv["peer_addr"] or "").strip()
    if not to:
        return {"ok": False, "error": "这个会话还没有对方地址"}
    acc = _acct(cv["account_id"] or None)
    if not acc:
        return {"ok": False, "error": "未配置邮箱账号，先到设置里加一个"}
    subject = cv["subject"] or "(无主题)"
    if not re.match(r"(?i)^\s*re\s*[:：]", subject):
        subject = "Re: " + subject
    body = (text or "").strip()
    if body and c.get("reply_quoted") and last_in is not None:
        head = f"{_QUOTE_HEAD}\n发件人：{last_in['from_name'] or ''} <{last_in['from_addr'] or ''}>\n" \
               f"时间：{last_in['sent_at'] or ''}\n主题：{last_in['subject'] or ''}\n"
        body = body + "\n\n" + head + "\n" + _quote(last_in["body_text"] or "")
    mid = ""
    err = ""
    try:
        mid = _smtp_send(acc, to, "", subject, body,
                         in_reply_to=(last_in["msgid"] if last_in is not None else ""))
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    # 发信失败也要落「已发送（未送出）」：否则用户以为发了，其实什么都没发生
    now = _now()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO mail_msgs(account_id, folder, uid, msgid, from_addr, from_name, to_addrs,
                 subject, sent_at, snippet, body_text, seen)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
            (acc["id"], "sent", f"conv-{int(datetime.now().timestamp() * 1000)}", mid,
             acc["email"], acc["label"] or acc["email"], to, subject, now,
             re.sub(r"\s+", " ", body)[:240], body))
        msg_id = cur.lastrowid
        conn.execute("INSERT OR IGNORE INTO mail_conv_msgs(conv_id,msg_id,direction,by_ai) "
                     "VALUES (?,?,'out',?)", (conv_id, msg_id, 1 if by_ai else 0))
        conn.execute("UPDATE mail_convs SET last_out_at=?, last_msg_id=?, status='answered', "
                     "turns=CASE WHEN ? THEN turns+1 ELSE turns END WHERE id=?",
                     (now, msg_id, 1 if by_ai else 0, conv_id))
        conn.commit()
    return {"ok": not err, "error": err, "message_id": mid, "msg_id": msg_id, "to": to,
            "subject": subject, "by_ai": by_ai}


def ai_reply(conv_id: int) -> dict:
    """让 AI 读最新来信并回一封信。"""
    from app import ai_copilot
    c = cfg()
    with get_conn() as conn:
        cv = conn.execute("SELECT * FROM mail_convs WHERE id=?", (conv_id,)).fetchone()
        if not cv:
            return {"ok": False, "error": "会话不存在"}
        cv = dict(cv)
        if cv["turns"] >= int(c.get("max_turns") or 6):
            return {"ok": False, "error": f"这个会话 AI 已回 {cv['turns']} 轮，达到上限 {c.get('max_turns')}，"
                                          "已停止自动回信（可在设置里调上限或人工回）"}
        last_in = conn.execute(
            """SELECT m.* FROM mail_conv_msgs cm JOIN mail_msgs m ON m.id=cm.msg_id
               WHERE cm.conv_id=? AND cm.direction='in' ORDER BY m.id DESC LIMIT 1""",
            (conv_id,)).fetchone()
        if last_in is None:
            return {"ok": False, "error": "这个会话里没有收到过邮件，无可回复内容"}
        history = [dict(r) for r in conn.execute(
            """SELECT m.from_addr, m.subject, m.sent_at, m.body_text, cm.direction
               FROM mail_conv_msgs cm JOIN mail_msgs m ON m.id=cm.msg_id
               WHERE cm.conv_id=? ORDER BY m.id DESC LIMIT 6""", (conv_id,)).fetchall()]
        sid = cv["ai_session_id"]
        if not sid:
            sess = ai_copilot.create_session(title=f"邮件 · {cv['peer_addr'] or cv['subject']}"[:30])
            sid = sess["id"]
            conn.execute("UPDATE mail_convs SET ai_session_id=? WHERE id=?", (sid, conv_id))
            conn.commit()
    ctx = "\n".join(
        f"[{'我方' if h['direction'] == 'out' else h['from_addr']}] {(h['body_text'] or '')[:400]}"
        for h in reversed(history))
    prompt = (
        "下面是工作台邮箱里的一段真实往来邮件。请站在邮箱主人的角度写一封回复邮件正文（不要写主题行，"
        "不要编造事实，需要补充的信息就直接问对方，简短、口语、中文）。\n"
        f"对方：{cv['peer_addr']}\n主题：{cv['subject']}\n\n最近往来：\n{ctx}\n\n"
        f"需要回复的最新一封：\n{(last_in['body_text'] or '')[:2000]}"
    )
    try:
        ans = ai_copilot.respond(sid, prompt)
    except Exception as e:
        return {"ok": False, "error": f"AI 生成失败：{type(e).__name__}: {e}"}
    text = (ans or {}).get("content") or ""
    if not text.strip():
        return {"ok": False, "error": "AI 没有给出可用正文（本机模型未就绪或规则未命中）"}
    sig = (c.get("signature") or "").strip()
    if sig:
        text = text.strip() + "\n\n" + sig
    res = reply(conv_id, text, by_ai=True)
    res["ai_text"] = text
    return res


# ---------------------------------------------------------------- 批量
def run_once(only_ready: bool = True, limit: int = 5) -> dict:
    """跑一轮驱动：归集新信 → 对「该回且最后一封是来信」的会话让 AI 回一封。"""
    c = cfg()
    ing = ingest()
    out = {"ok": True, "cfg_enabled": bool(c.get("enabled")), "ingest": ing, "replied": [], "skipped": []}
    if not c.get("enabled"):
        out["note"] = "驱动未开启（设置 › 邮箱驱动对话）"
        return out
    with get_conn() as conn:
        rows = _rows(conn, """SELECT cv.* FROM mail_convs cv WHERE cv.status!='closed' AND cv.ai_enabled=1
                              ORDER BY COALESCE(cv.last_msg_id,0) DESC LIMIT 50""")
        pending = []
        for cv in rows:
            last_dir = conn.execute(
                "SELECT cm.direction FROM mail_conv_msgs cm WHERE cm.conv_id=? "
                "ORDER BY cm.id DESC LIMIT 1", (cv["id"],)).fetchone()
            if not last_dir or last_dir[0] != "in":
                continue          # 最后一封是我们发的：等对方回，不要自说自话
            drive, reason = should_drive(cv["peer_addr"], cv["subject"], c)
            if not drive:
                out["skipped"].append({"id": cv["id"], "why": reason})
                continue
            pending.append(cv["id"])
    for cid in pending[:limit]:
        r = ai_reply(cid)
        out["replied"].append({"id": cid, "ok": r.get("ok"), "error": r.get("error"),
                               "message_id": r.get("message_id")})
    return out


def sweep() -> dict:
    """后台任务入口：按配置间隔节流跑一轮。"""
    from app.db import get_conn as _gc
    c = cfg()
    if not c.get("enabled"):
        return {"ok": True, "skipped": "disabled"}
    iv = int(c.get("interval_sec") or 120)
    with _gc() as conn:
        last = conn.execute("SELECT value FROM settings WHERE key='mail.driver.last_run'").fetchone()
    now = datetime.now(timezone.utc)
    if last and last[0]:
        try:
            prev = datetime.fromisoformat(last[0])
            if (now - prev).total_seconds() < iv:
                return {"ok": True, "skipped": "interval"}
        except Exception:
            pass
    with _gc() as conn:
        conn.execute("INSERT INTO settings(key,value) VALUES ('mail.driver.last_run',?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (now.isoformat(timespec="seconds"),))
        conn.commit()
    return run_once()
