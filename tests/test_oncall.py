"""值班表自动派单 + 站内通知保留期清理。"""
import uuid
from datetime import datetime, timedelta, timezone

from app import notify, oncall, tickets_sla
from app.db import get_conn
from app.retention import purge_notifications


def _user(role="admin"):
    with get_conn() as conn:
        r = conn.execute("SELECT id FROM roles WHERE name=?", (role,)).fetchone()
        uid = conn.execute("INSERT INTO users(username, password_hash) VALUES (?, 'x')",
                           (f"oc_{role}_" + uuid.uuid4().hex[:6],)).lastrowid
        conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)", (uid, r["id"]))
        conn.commit()
    return uid


def _fmt(dt):
    return dt.replace(tzinfo=None, microsecond=0).strftime("%Y-%m-%d %H:%M:%S")


def _now():
    return datetime.now(timezone.utc)


def _clear_roster():
    with get_conn() as conn:
        conn.execute("DELETE FROM oncall_roster")
        conn.commit()


def _overdue_ticket(priority="urgent", hours=3.0):
    created = _fmt(_now() - timedelta(hours=hours))
    with get_conn() as conn:
        tid = conn.execute(
            "INSERT INTO tickets(subject, body, priority, status, created_at) VALUES (?,?,?,'open',?)",
            ("值班测试单", "内容", priority, created)).lastrowid
        tickets_sla.apply_policy(conn, tid, priority, created)
        conn.commit()
    return tid


def test_escalation_auto_assigns_oncall_and_notifies(client):
    _clear_roster()
    uid = _user()
    oncall.add(1, uid, _fmt(_now() - timedelta(hours=1)), _fmt(_now() + timedelta(hours=7)), "白班")
    tid = _overdue_ticket()

    res = tickets_sla.sweep_once()
    esc = [e for e in res["escalated"] if e["ticket_id"] == tid]
    assert esc and esc[0]["to"] == 1 and esc[0]["assignee_id"] == uid

    with get_conn() as conn:
        row = conn.execute("SELECT assignee_id, escalate_level FROM tickets WHERE id=?", (tid,)).fetchone()
        events = [e["event"] for e in conn.execute(
            "SELECT event FROM ticket_events WHERE ticket_id=? ORDER BY id", (tid,)).fetchall()]
    assert row["assignee_id"] == uid and row["escalate_level"] == 1
    assert "assigned" in events

    heads = {"X-User-Id": str(uid)}
    items = client.get("/api/notifications", headers=heads).json()["items"]
    assert any(i["kind"] == "ticket.assigned" for i in items)
    # 再扫一遍不重复派单/不重复发信
    before = len(items)
    tickets_sla.sweep_once()
    assert len(client.get("/api/notifications", headers=heads).json()["items"]) == before


def test_expired_or_missing_shift_leaves_ticket_unassigned(client):
    _clear_roster()
    uid = _user()
    oncall.add(1, uid, _fmt(_now() - timedelta(hours=10)), _fmt(_now() - timedelta(hours=2)), "昨天夜班")
    tid = _overdue_ticket()

    res = tickets_sla.sweep_once()
    esc = [e for e in res["escalated"] if e["ticket_id"] == tid][0]
    assert esc["to"] == 1 and "assignee_id" not in esc
    with get_conn() as conn:
        assert conn.execute("SELECT assignee_id FROM tickets WHERE id=?", (tid,)).fetchone()["assignee_id"] is None
    assert oncall.snapshot()["1"] is None


def test_roster_endpoints(client):
    _clear_roster()
    admin_id = _user()
    staff_id = _user("creator" if _has_role("creator") else "viewer")
    heads = {"X-User-Id": str(admin_id)}
    start = _fmt(_now() - timedelta(minutes=5))
    end = _fmt(_now() + timedelta(hours=2))

    created = client.post("/api/admin/oncall", json={"level": 2, "user_id": staff_id,
                                                     "start_at": start, "end_at": end, "note": "顶班"},
                          headers=heads).json()
    assert created["level"] == 2 and created["user_id"] == staff_id

    listed = client.get("/api/admin/oncall", headers=heads).json()
    assert listed["current"]["2"]["user_id"] == staff_id
    assert client.get("/api/oncall/current", headers={"X-User-Id": str(staff_id)}).json()["2"]["user_id"] == staff_id

    assert client.post("/api/admin/oncall", json={"level": 9, "user_id": staff_id,
                                                  "start_at": start, "end_at": end}, headers=heads).status_code == 422
    assert client.post("/api/admin/oncall", json={"level": 1, "user_id": staff_id,
                                                  "start_at": start, "end_at": end},
                       headers={"X-User-Id": str(staff_id)}).status_code == 403
    assert client.delete(f"/api/admin/oncall/{created['id']}", headers=heads).json()["status"] == "deleted"
    assert client.delete(f"/api/admin/oncall/{created['id']}", headers=heads).status_code == 404


def _has_role(name):
    with get_conn() as conn:
        return conn.execute("SELECT 1 FROM roles WHERE name=?", (name,)).fetchone() is not None


def test_notification_retention_purge(client):
    uid = _user()
    with get_conn() as conn:
        old = conn.execute(
            "INSERT INTO notifications(user_id, kind, title, created_at) VALUES (?,?,?,datetime('now','-120 days'))",
            (uid, "ticket.sla_breach", "旧通知")).lastrowid
        fresh = conn.execute(
            "INSERT INTO notifications(user_id, kind, title) VALUES (?,?,?)",
            (uid, "ticket.sla_warning", "新通知")).lastrowid
        conn.commit()

    assert purge_notifications() >= 1
    with get_conn() as conn:
        assert conn.execute("SELECT 1 FROM notifications WHERE id=?", (old,)).fetchone() is None
        assert conn.execute("SELECT 1 FROM notifications WHERE id=?", (fresh,)).fetchone() is not None
