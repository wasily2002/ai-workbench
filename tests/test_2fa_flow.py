"""切片 4：2FA 全流程（enroll → verify → 登录必须带 totp）。"""
import pyotp

from app.db import get_conn


def _reset_user(username):
    """测试可重复：先清掉同名账号及其会话/角色（2FA 状态会影响下次登录）。"""
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if row:
            for table in ("user_roles", "user_sessions", "password_resets"):
                conn.execute(f"DELETE FROM {table} WHERE user_id=?", (row["id"],))
            conn.execute("DELETE FROM users WHERE id=?", (row["id"],))
            conn.commit()


def _register_login(client, username="twofa_user"):
    _reset_user(username)
    client.post("/api/auth/register", json={"username": username, "password": "Passw0rd!123"})
    r = client.post("/api/auth/login", json={"username": username, "password": "Passw0rd!123"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_2fa_enroll_verify_login(client):
    token = _register_login(client)
    h = {"Authorization": f"Bearer {token}"}

    en = client.post("/api/auth/2fa/enroll", headers=h).json()
    assert en["secret"] and en["otpauth_url"].startswith("otpauth://totp/")

    code = pyotp.TOTP(en["secret"]).now()
    ver = client.post("/api/auth/2fa/verify", json={"code": code}, headers=h).json()
    assert ver["ok"] is True and ver["enabled"] is True

    # 已开启 2FA：不带 totp 必须拒
    r = client.post("/api/auth/login", json={"username": "twofa_user", "password": "Passw0rd!123"})
    assert r.status_code == 401
    assert "invalid_totp" in r.text

    # 错码也拒
    r2 = client.post("/api/auth/login", json={"username": "twofa_user", "password": "Passw0rd!123",
                                              "totp": "000000"})
    assert r2.status_code == 401

    # 正确码放行
    code2 = pyotp.TOTP(en["secret"]).now()
    ok = client.post("/api/auth/login", json={"username": "twofa_user", "password": "Passw0rd!123", "totp": code2})
    assert ok.status_code == 200, ok.text
    assert ok.json()["token"]


def test_2fa_disable_requires_code(client):
    token = _register_login(client, "twofa_off")
    h = {"Authorization": f"Bearer {token}"}
    en = client.post("/api/auth/2fa/enroll", headers=h).json()
    client.post("/api/auth/2fa/verify", json={"code": pyotp.TOTP(en["secret"]).now()}, headers=h)

    bad = client.post("/api/auth/2fa/disable", json={"code": "000000"}, headers=h).json()
    assert bad["ok"] is False

    good = client.post("/api/auth/2fa/disable",
                       json={"code": pyotp.TOTP(en["secret"]).now()}, headers=h).json()
    assert good["ok"] is True and good["enabled"] is False
    # 关闭后可无 totp 登录
    assert client.post("/api/auth/login", json={"username": "twofa_off",
                                                "password": "Passw0rd!123"}).status_code == 200
