"""P0-3 RBAC：Bearer token 走真路由，无权限必须 403。"""
from app.db import get_conn


def _register_login(client, username="rbac_user"):
    client.post("/api/auth/register", json={"username": username, "password": "Passw0rd!123"})
    r = client.post("/api/auth/login", json={"username": username, "password": "Passw0rd!123"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_rbac_with_bearer(client):
    token = _register_login(client)
    h = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/auth/me", headers=h)
    assert me.status_code == 200, me.text

    # creator 没有 finance:refund
    r = client.post("/api/finance/refund", json={"payment_id": 1, "reason": "x"}, headers=h)
    assert r.status_code == 403, r.text
    assert "forbidden:finance:refund" in r.text

    r2 = client.post("/api/finance/settle", json={"order_id": 1}, headers=h)
    assert r2.status_code == 403

    # 无凭据 → 401
    r3 = client.post("/api/finance/refund", json={"payment_id": 1})
    assert r3.status_code == 401


def test_rbac_admin_can_refund(client):
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM users WHERE username='rbac_admin'").fetchone()
        if row:
            uid = row["id"]
        else:
            uid = conn.execute("INSERT INTO users(username, password_hash, display_name) "
                               "VALUES ('rbac_admin','x','admin')").lastrowid
        rid = conn.execute("SELECT id FROM roles WHERE name='admin'").fetchone()["id"]
        conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)", (uid, rid))
        conn.commit()
    r = client.post("/api/finance/refund", json={"payment_id": 1}, headers={"X-User-Id": str(uid)})
    # admin 有 *，走到业务层：payment 1 不存在 → ValueError 由上层 500 / 或已退款
    assert r.status_code in (200, 400, 404, 409, 500), r.text
    assert "forbidden" not in r.text
