"""切片 4 尾巴：敏感操作二次验证（改密 / 退款 / 分账）。"""
import uuid

import pyotp

from app.db import get_conn


def _mk_user(client, username, with_2fa=False):
    client.post("/api/auth/register", json={"username": username, "password": "Passw0rd!123"})
    token = client.post("/api/auth/login",
                        json={"username": username, "password": "Passw0rd!123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    secret = None
    if with_2fa:
        en = client.post("/api/auth/2fa/enroll", headers=h).json()
        client.post("/api/auth/2fa/verify", json={"code": pyotp.TOTP(en["secret"]).now()}, headers=h)
        secret = en["secret"]
    return h, secret


def test_password_change_without_2fa(client):
    h, _ = _mk_user(client, "pw" + uuid.uuid4().hex[:6])
    r = client.post("/api/auth/password",
                    json={"old_password": "Passw0rd!123", "new_password": "NewPassw0rd!456"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["revoked_sessions"] >= 1
    # 旧 token 已被吊销
    assert client.get("/api/auth/me", headers=h).status_code == 401


def test_password_change_requires_step_up_when_2fa_on(client):
    username = "pw2fa" + uuid.uuid4().hex[:6]
    h, secret = _mk_user(client, username, with_2fa=True)

    no_code = client.post("/api/auth/password",
                          json={"old_password": "Passw0rd!123", "new_password": "NewPassw0rd!456"}, headers=h)
    assert no_code.status_code == 401 and no_code.json()["detail"] == "step_up_required"

    bad = client.post("/api/auth/password",
                      json={"old_password": "Passw0rd!123", "new_password": "NewPassw0rd!456", "totp": "000000"},
                      headers=h)
    assert bad.status_code == 403 and bad.json()["detail"] == "invalid_step_up_code"

    good = client.post("/api/auth/password",
                       json={"old_password": "Passw0rd!123", "new_password": "NewPassw0rd!456",
                             "totp": pyotp.TOTP(secret).now()}, headers=h)
    assert good.status_code == 200, good.text

    # 新密码 + 新 TOTP 能登录，旧密码不能
    assert client.post("/api/auth/login", json={"username": username, "password": "Passw0rd!123"}).status_code == 401
    relogin = client.post("/api/auth/login", json={"username": username, "password": "NewPassw0rd!456",
                                                   "totp": pyotp.TOTP(secret).now()})
    assert relogin.status_code == 200


def test_password_change_rejects_wrong_old(client):
    h, _ = _mk_user(client, "pwo" + uuid.uuid4().hex[:6])
    r = client.post("/api/auth/password",
                    json={"old_password": "wrong-one", "new_password": "NewPassw0rd!456"}, headers=h)
    assert r.status_code == 401 and r.json()["detail"] == "invalid_old_password"


def _admin_uid():
    with get_conn() as conn:
        admin = conn.execute("SELECT id FROM roles WHERE name='admin'").fetchone()
        cur = conn.execute("INSERT INTO users(username, password_hash) VALUES (?, 'x')",
                           ("adm" + uuid.uuid4().hex[:6],))
        uid = cur.lastrowid
        conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)", (uid, admin["id"]))
        conn.commit()
    return uid


def test_finance_refund_requires_step_up(client, seed_order):
    uid = _admin_uid()
    h = {"X-User-Id": str(uid)}
    order = seed_order()
    # 该 admin 未开 2FA：不阻断（MVP 口径），只验证接口连通
    r = client.post("/api/finance/refund", json={"payment_id": 999999, "reason": "test"}, headers=h)
    assert r.status_code in (200, 404), r.text

    # 开启 2FA 后：不带码 → 401 step_up_required
    with get_conn() as conn:
        secret = pyotp.random_base32()
        conn.execute("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE id=?", (secret, uid))
        conn.commit()
    r2 = client.post("/api/finance/refund", json={"payment_id": 999999, "reason": "test"}, headers=h)
    assert r2.status_code == 401 and r2.json()["detail"] == "step_up_required"

    r3 = client.post("/api/finance/refund",
                     json={"payment_id": 999999, "reason": "test", "totp": pyotp.TOTP(secret).now()}, headers=h)
    assert r3.status_code in (200, 404), r3.text
