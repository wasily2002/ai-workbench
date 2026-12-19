"""P1-5：RBAC 权限点与高风险审批流。"""
import uuid

from app.rbac import get_user_permissions, require
from app.db import get_conn


def test_role_permissions_seeded():
    with get_conn() as conn:
        admin = conn.execute("SELECT id FROM roles WHERE name='admin'").fetchone()
        user = conn.execute("INSERT INTO users(username, password_hash) VALUES (?, 'x')",
                            ("rbac" + uuid.uuid4().hex[:6],))
        uid = user.lastrowid
        conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)", (uid, admin["id"]))
        conn.commit()
    assert "*" in get_user_permissions(uid)


def test_approval_flow(client):
    uid = 1
    r = client.post("/api/admin/approvals", json={"type": "refund", "ref_id": 12345},
                    headers={"X-User-Id": str(uid)})
    assert r.status_code == 200
    aid = r.json()["id"]
    d = client.post(f"/api/admin/approvals/{aid}/decide", json={"approve": True, "comment": "ok"},
                    headers={"X-User-Id": str(uid)})
    assert d.status_code == 200 and d.json()["status"] == "approved"


def test_require_decorator_blocks_missing_permission():
    from fastapi import HTTPException
    import pytest

    @require("finance:refund")
    def handler(user_id=0):
        return {"ok": True}

    with pytest.raises(HTTPException) as exc:
        handler(user_id=999999)
    assert exc.value.status_code == 403
