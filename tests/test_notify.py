"""站内通知：SLA 临近 / 超时 / 升级给 ops 值班人发信，且不重复发。"""
import uuid
from datetime import datetime, timedelta, timezone

from app import notify, tickets_sla
from app.db import get_conn


def _admin():
    """造一个 admin 用户（=ops 值班人），返回 (uid, headers)。"""
    with get_conn() as conn:
        role = conn.execute("SELECT id FROM roles WHERE name='admin'").fetchone()
        uid = conn.execute("INSERT INTO users(username, password_hash) VALUES (?, 'x')",
                           ("ntf_adm" + uuid.uuid4().hex[:6],)).lastrowid
        conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)", (uid, role["id"]))
        conn.commit()
    return uid, {"X-User-Id": str(uid)}


def _overdue_ticket(priority="urgent", age_hours=3.0):
    """直接落库一张"已经挂了 N 小时"的单，返回 ticket_id。"""
    created = (datetime.now(timezone.utc) - timedelta(hours=age_hours)).replace(tzinfo=None, microsecond=0)
    ts = created.strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        tid = conn.execute(
            "INSERT INTO tickets(subject, body, priority, status, created_at) VALUES (?,?,?,'open',?)",
            ("通知测试单", "内容", priority, ts)).lastrowid
        tickets_sla.apply_policy(conn, tid, priority, ts)
        conn.commit()
    return tid


def _mine(uid, kind=None):
    sql = "SELECT * FROM notifications WHERE user_id=?"
    args = [uid]
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def test_breach_and_escalate_notify_ops_once(client):
    uid, _ = _admin()
    tid = _overdue_ticket("urgent", 3.0)

    first = tickets_sla.sweep_once()
    assert first["breached"] >= 1
    kinds = sorted(n["kind"] for n in _mine(uid))
    assert "ticket.sla_breach" in kinds
    assert "ticket.sla_escalated" in kinds
    before = len(_mine(uid))

    second = tickets_sla.sweep_once()  # 再扫一遍：事件与通知都不应重复
    assert second["due_soon"] == 0
    assert len(_mine(uid)) == before

    with get_conn() as conn:
        tid_status = conn.execute("SELECT escalate_level FROM tickets WHERE id=?", (tid,)).fetchone()
    assert tid_status["escalate_level"] == 1


def test_warning_notification_single_shot(client):
    uid, _ = _admin()
    _overdue_ticket("urgent", 0.85)  # 剩余 9 分钟 ≤ 25% 窗口

    assert tickets_sla.sweep_once()["due_soon"] >= 1
    warn = _mine(uid, "ticket.sla_warning")
    assert len(warn) == 1 and warn[0]["read_at"] is None

    tickets_sla.sweep_once()
    assert len(_mine(uid, "ticket.sla_warning")) == 1


def test_read_endpoints_and_summary(client):
    uid, headers = _admin()
    _overdue_ticket("urgent", 3.0)
    tickets_sla.sweep_once()

    listed = client.get("/api/notifications", headers=headers).json()
    assert listed["unread"] >= 2
    assert listed["items"][0]["ref_type"] == "ticket"

    first_id = listed["items"][0]["id"]
    assert client.post(f"/api/notifications/{first_id}/read", headers=headers).json()["changed"] is True
    assert client.post(f"/api/notifications/{first_id}/read", headers=headers).json()["changed"] is False

    assert client.get("/api/notifications/count", headers=headers).json()["unread"] == listed["unread"] - 1
    assert client.post("/api/notifications/read_all", headers=headers).json()["changed"] >= 1
    assert client.get("/api/notifications/count", headers=headers).json()["unread"] == 0

    s = tickets_sla.summary()
    assert s["notify"]["total"] >= 2 and s["notify"]["unread"] >= 0 and s["notify"]["last_at"]


def test_notify_is_per_user(client):
    """两个值班人各得一份，互不覆盖。"""
    uid1, h1 = _admin()
    uid2, h2 = _admin()
    _overdue_ticket("urgent", 3.0)
    tickets_sla.sweep_once()
    assert len(_mine(uid1)) >= 2 and len(_mine(uid2)) >= 2
    id1 = client.get("/api/notifications", headers=h1).json()["items"][0]["id"]
    n2_before = client.get("/api/notifications", headers=h2).json()["unread"]
    client.post(f"/api/notifications/{id1}/read", headers=h1)
    assert client.get("/api/notifications", headers=h2).json()["unread"] == n2_before
    assert notify.unread_count(uid1) < notify.unread_count(uid2)
