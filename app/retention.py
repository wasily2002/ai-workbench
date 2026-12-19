import asyncio
from app.db import get_conn

RETENTION = {"id_number": 365*5, "phone": 365*3, "email": 365*3, "realname": 365*5}
NOTIFY_RETENTION_DAYS = 90


def register_retention(conn, data_type, ref_table, ref_id):
    days = RETENTION.get(data_type, 365)
    conn.execute("INSERT INTO personal_data_retention(data_type, ref_table, ref_id, retention_days, expires_at) VALUES (?,?,?,?,datetime('now', ?))",
                 (data_type, ref_table, ref_id, days, f"+{days} days"))


def purge_notifications(days=NOTIFY_RETENTION_DAYS):
    """站内通知保留 N 天（默认 90），到期即删；只删已读或超期的，不区分业务域。"""
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM notifications WHERE created_at < datetime('now', ?)",
                           (f"-{int(days)} days",))
        conn.commit()
        return cur.rowcount


def purge_expired():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM personal_data_retention WHERE expires_at<datetime('now')").fetchall()
        n = 0
        for r in rows:
            if r["ref_table"] == "realname_verifications":
                conn.execute("UPDATE realname_verifications SET id_number_enc=NULL WHERE id=?", (r["ref_id"],))
            conn.execute("DELETE FROM personal_data_retention WHERE id=?", (r["id"],))
            conn.execute("INSERT INTO privacy_audit(action, ref_table, ref_id, detail) VALUES ('purge',?,?,?)",
                         (r["ref_table"], r["ref_id"], r["data_type"]))
            n += 1
        conn.commit()
    return n


async def retention_purge_task():
    while True:
        try: purge_expired()
        except Exception: pass
        try: purge_notifications()
        except Exception: pass
        await asyncio.sleep(3600)
