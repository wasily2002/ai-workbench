"""切片 7（P1）：工单 SLA 计时、临近提醒、超时升级。"""
from datetime import datetime, timedelta, timezone

import pytest

from app import tickets_sla
from app.db import get_conn

H = {"X-User-Id": "1"}


def _admin_headers():
    """sweep 需要 admin:ops；测试里造一个 admin 走 X-User-Id（ALLOW_X_USER_ID=true）。"""
    import uuid

    with get_conn() as conn:
        role = conn.execute("SELECT id FROM roles WHERE name='admin'").fetchone()
        uid = conn.execute("INSERT INTO users(username, password_hash) VALUES (?, 'x')",
                           ("sla_adm" + uuid.uuid4().hex[:6],)).lastrowid
        conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)", (uid, role["id"]))
        conn.commit()
    return {"X-User-Id": str(uid)}


def _utc(delta_hours=0):
    return (datetime.now(timezone.utc) + timedelta(hours=delta_hours)).replace(tzinfo=None, microsecond=0)


def _ticket(client, priority="normal", age_hours=0):
    body = {"subject": "sla 测试", "body": "内容", "priority": priority}
    tid = client.post("/api/admin/tickets", json=body, headers=H).json()["id"]
    if age_hours:
        created = (_utc() - timedelta(hours=age_hours)).strftime("%Y-%m-%d %H:%M:%S")
        with get_conn() as conn:
            conn.execute("UPDATE tickets SET created_at=? WHERE id=?", (created, tid))
            conn.commit()
        tickets_sla_rebase(client, tid, priority, created)
    return tid


def tickets_sla_rebase(client, tid, priority, created):
    """把 SLA 到期时间按新的 created_at 重算（模拟"这张单已经挂了 N 小时"）。"""
    with get_conn() as conn:
        tickets_sla.apply_policy(conn, tid, priority, created)
        conn.commit()


def test_create_sets_sla_by_priority(client):
    body = client.post("/api/admin/tickets", json={"subject": "急单", "body": "x", "priority": "urgent"},
                       headers=H).json()
    assert body["sla_hours"] == 1 and body["resolution_hours"] == 4
    assert body["sla_due_at"] and body["resolution_due_at"]

    low = client.post("/api/admin/tickets", json={"subject": "慢单", "body": "x", "priority": "low"},
                      headers=H).json()
    assert low["sla_hours"] == 24 and low["resolution_hours"] == 72

    # 未知优先级回落 normal
    odd = client.post("/api/admin/tickets", json={"subject": "奇怪", "body": "x", "priority": "whatever"},
                      headers=H).json()
    assert odd["sla_hours"] == 8


def test_detail_exposes_sla_state(client):
    tid = _ticket(client, "normal")
    d = client.get(f"/api/admin/tickets/{tid}").json()
    sla = d["sla"]
    assert sla["next_target"] == "respond"
    assert sla["breached"] is False
    assert sla["remaining_seconds"] > 8 * 3600 - 120      # 刚建的单，还差不到 8h
    assert sla["escalate_level"] == 0
    assert any(e["event"] == "sla_set" for e in d["events"])


def test_first_public_reply_starts_resolve_clock(client):
    tid = _ticket(client, "urgent")
    r = client.post(f"/api/admin/tickets/{tid}/reply", json={"body": "内部备注", "internal": True}, headers=H).json()
    assert r["first_response"] is False, "内部备注不算首次响应"

    r2 = client.post(f"/api/admin/tickets/{tid}/reply", json={"body": "已收到，正在处理"}, headers=H).json()
    assert r2["first_response"] is True

    d = client.get(f"/api/admin/tickets/{tid}").json()
    assert d["first_response_at"]
    assert d["sla"]["next_target"] == "resolve"

    # 第二次回复不再覆盖首响时间
    first_at = d["first_response_at"]
    client.post(f"/api/admin/tickets/{tid}/reply", json={"body": "再补一句"}, headers=H)
    assert client.get(f"/api/admin/tickets/{tid}").json()["first_response_at"] == first_at


def test_warning_event_once_then_breach_escalates(client):
    # urgent：1h 响应；把单做到 50 分钟前创建 → 剩余 10 分钟 < 25%，应发临近提醒
    tid = _ticket(client, "urgent", age_hours=0.83)
    r1 = client.post("/api/admin/tickets/sla/sweep", headers=_admin_headers()).json()
    assert r1["due_soon"] >= 1
    # 再扫一次不重复发
    r2 = client.post("/api/admin/tickets/sla/sweep", headers=_admin_headers()).json()
    d = client.get(f"/api/admin/tickets/{tid}").json()
    soon_events = [e for e in d["events"] if e["event"].startswith("due_soon")]
    assert len(soon_events) == 1, "临近提醒必须只发一次"

    # 做到 2 小时前创建 → 首次响应已超时 → breach + 升到 L1
    tickets_sla_rebase(client, tid, "urgent", (_utc() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"))
    r3 = client.post("/api/admin/tickets/sla/sweep", headers=_admin_headers()).json()
    assert r3["breached"] >= 1
    d2 = client.get(f"/api/admin/tickets/{tid}").json()
    assert d2["sla"]["breached"] is True
    assert d2["escalate_level"] == 1
    assert d2["status"] == "escalated"
    assert d2["breach_at"]


def test_resolve_overdue_escalates_to_l2_then_l3(client):
    tid = _ticket(client, "urgent")
    client.post(f"/api/admin/tickets/{tid}/reply", json={"body": "已响应"}, headers=H)
    # 5 小时前创建、已响应 → 解决线（4h）已超时 1h → L2
    created = (_utc() - timedelta(hours=5)).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute("UPDATE tickets SET created_at=?, first_response_at=? WHERE id=?", (created, created, tid))
        conn.commit()
        tickets_sla.apply_policy(conn, tid, "urgent", created)
        conn.commit()
    client.post("/api/admin/tickets/sla/sweep", headers=_admin_headers())
    d = client.get(f"/api/admin/tickets/{tid}").json()
    assert d["escalate_level"] == 2

    # 再挂 4 小时（超过一个解决窗口）→ L3
    created2 = (_utc() - timedelta(hours=9)).strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        conn.execute("UPDATE tickets SET created_at=?, first_response_at=? WHERE id=?", (created2, created2, tid))
        conn.commit()
        tickets_sla.apply_policy(conn, tid, "urgent", created2)
        conn.commit()
    client.post("/api/admin/tickets/sla/sweep", headers=_admin_headers())
    assert client.get(f"/api/admin/tickets/{tid}").json()["escalate_level"] == 3


def test_closed_ticket_not_swept(client):
    tid = _ticket(client, "urgent", age_hours=5)
    client.post(f"/api/admin/tickets/{tid}/close", json={}, headers=H)
    client.post("/api/admin/tickets/sla/sweep", headers=_admin_headers())
    d = client.get(f"/api/admin/tickets/{tid}").json()
    assert d["status"] == "closed"
    assert d["sla"]["next_target"] == "closed"
    assert d["escalate_level"] == 0, "已关闭的工单不升级"


def test_summary_and_assign(client):
    tid = _ticket(client, "high", age_hours=5)   # 5h > 4h 响应线 → 超时
    s = client.get("/api/admin/tickets/sla/summary", headers=H).json()
    assert s["total_open"] >= 1
    assert s["breached"] >= 1
    assert s["by_priority"]["high"] >= 1
    assert s["next_due"] and "remaining_seconds" in s["next_due"]

    a = client.post(f"/api/admin/tickets/{tid}/assign", json={"assignee_id": 7}, headers=H).json()
    assert a["assignee_id"] == 7
    assert any(e["event"] == "assigned" for e in client.get(f"/api/admin/tickets/{tid}").json()["events"])


def test_ticket_404s(client):
    assert client.get("/api/admin/tickets/999999").status_code == 404
    assert client.post("/api/admin/tickets/999999/reply", json={"body": "x"}, headers=H).status_code == 404
    assert client.post("/api/admin/tickets/999999/assign", json={"assignee_id": 1}, headers=H).status_code == 404


def test_policy_table_is_complete():
    for prio in ("urgent", "high", "normal", "low"):
        p = tickets_sla.policy_for(prio)
        assert p["respond"] < p["resolve"]
