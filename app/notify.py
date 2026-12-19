"""站内通知（in-app notifications）。

用途：SLA 临近提醒 / 超时 / 升级时，给 **ops 值班人**（拥有 admin 角色的用户）各发一条站内信，
落在 `notifications` 表里，由 `/api/notifications/*` 读取与已读。不依赖 SMTP，属可上线的闭环最小实现。

幂等：`dedupe_key` + `(user_id, dedupe_key)` 唯一索引，重复扫单不会重复发信
（与 `ticket_events` 的双保险，事件是业务审计，通知是给人看的）。
"""
from app.db import get_conn

UTC_FMT = "%Y-%m-%d %H:%M:%S"


def ops_user_ids(conn=None):
    """值班人 = 拥有 admin 角色的活跃用户；没有 admin 时退化为 1 号用户，保证不漏报。"""
    own = conn is None
    conn = conn or get_conn()
    try:
        rows = conn.execute(
            """SELECT DISTINCT ur.user_id FROM user_roles ur JOIN roles r ON r.id=ur.role_id
               WHERE r.name='admin' ORDER BY ur.user_id""").fetchall()
        ids = [r["user_id"] for r in rows]
        if not ids:
            row = conn.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
            if row:
                ids = [row["id"]]
        return ids
    finally:
        if own:
            conn.close()


def notify(kind, title, body="", link="", ref_type="", ref_id=None, dedupe_key="", conn=None):
    """给所有值班人发一条站内信；返回真正新增的条数（被去重的不算）。"""
    own = conn is None
    conn = conn or get_conn()
    try:
        inserted = 0
        for uid in ops_user_ids(conn):
            cur = conn.execute(
                """INSERT OR IGNORE INTO notifications
                   (user_id, kind, title, body, link, ref_type, ref_id, dedupe_key)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (uid, kind, title, body, link, ref_type, ref_id, dedupe_key))
            inserted += 1 if cur.rowcount else 0
        if own:
            conn.commit()
        return inserted
    finally:
        if own:
            conn.close()


def notify_to(user_id, kind, title, body="", link="", ref_type="", ref_id=None, dedupe_key="", conn=None):
    """只发给某一个人（例如值班表命中的当班人）。去重键按收件人维度生效。"""
    own = conn is None
    conn = conn or get_conn()
    try:
        cur = conn.execute(
            """INSERT OR IGNORE INTO notifications
               (user_id, kind, title, body, link, ref_type, ref_id, dedupe_key)
               VALUES (?,?,?,?,?,?,?,?)""",
            (int(user_id), kind, title, body, link, ref_type, ref_id, dedupe_key))
        if own:
            conn.commit()
        return 1 if cur.rowcount else 0
    finally:
        if own:
            conn.close()


def list_for(user_id, limit=50, unread_only=False):
    sql = "SELECT id, kind, title, body, link, ref_type, ref_id, read_at, created_at FROM notifications WHERE user_id=?"
    if unread_only:
        sql += " AND read_at IS NULL"
    sql += " ORDER BY id DESC LIMIT ?"
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, (user_id, limit)).fetchall()]


def unread_count(user_id):
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) c FROM notifications WHERE user_id=? AND read_at IS NULL",
                            (user_id,)).fetchone()["c"]


def mark_read(user_id, notification_id):
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE notifications SET read_at=datetime('now') WHERE id=? AND user_id=? AND read_at IS NULL",
            (notification_id, user_id))
        conn.commit()
        return cur.rowcount > 0


def mark_all_read(user_id):
    with get_conn() as conn:
        cur = conn.execute("UPDATE notifications SET read_at=datetime('now') WHERE user_id=? AND read_at IS NULL",
                           (user_id,))
        conn.commit()
        return cur.rowcount


def stats(ref_type="ticket"):
    """状态页/管理台用：某业务域的累计与未读，不区分具体收件人。"""
    where = "WHERE ref_type=?" if ref_type else ""
    args = (ref_type,) if ref_type else ()
    with get_conn() as conn:
        row = conn.execute(
            f"SELECT COUNT(*) total, SUM(CASE WHEN read_at IS NULL THEN 1 ELSE 0 END) unread, MAX(created_at) last_at "
            f"FROM notifications {where}", args).fetchone()
    return {"total": row["total"] or 0, "unread": row["unread"] or 0, "last_at": row["last_at"]}
