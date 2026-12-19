"""切片 4 尾巴：2FA 备份码（一次性 / 轮换 / 关闭即清空）。"""
import pyotp

from app.db import get_conn


def _fresh(username):
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if row:
            for t in ("user_roles", "user_sessions", "password_resets", "twofa_backup_codes"):
                conn.execute(f"DELETE FROM {t} WHERE user_id=?", (row["id"],))
            conn.execute("DELETE FROM users WHERE id=?", (row["id"],))
            conn.commit()


def _user_with_2fa(client, username="backup_user"):
    _fresh(username)
    client.post("/api/auth/register", json={"username": username, "password": "Passw0rd!123"})
    token = client.post("/api/auth/login",
                        json={"username": username, "password": "Passw0rd!123"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    en = client.post("/api/auth/2fa/enroll", headers=h).json()
    client.post("/api/auth/2fa/verify", json={"code": pyotp.TOTP(en["secret"]).now()}, headers=h)
    return h, en["secret"]


def test_issue_requires_totp_when_enabled(client):
    h, secret = _user_with_2fa(client, "backup_issue")
    # 不给码 → 401 step_up_required
    r = client.post("/api/auth/2fa/backup-codes", json={}, headers=h)
    assert r.status_code == 401 and r.json()["detail"] == "step_up_required"
    # 给错码 → 403
    r2 = client.post("/api/auth/2fa/backup-codes", json={"totp": "000000"}, headers=h)
    assert r2.status_code == 403
    # 给对码 → 8 枚
    r3 = client.post("/api/auth/2fa/backup-codes",
                     json={"totp": pyotp.TOTP(secret).now()}, headers=h)
    assert r3.status_code == 200
    codes = r3.json()["codes"]
    assert len(codes) == 8 and all(len(c) == 9 and c[4] == "-" for c in codes)


def test_backup_code_login_is_one_time(client):
    h, secret = _user_with_2fa(client, "backup_login")
    codes = client.post("/api/auth/2fa/backup-codes",
                        json={"totp": pyotp.TOTP(secret).now()}, headers=h).json()["codes"]
    code = codes[0]

    ok = client.post("/api/auth/login",
                     json={"username": "backup_login", "password": "Passw0rd!123", "backup_code": code})
    assert ok.status_code == 200, ok.text

    # 同一枚码第二次必须失败
    again = client.post("/api/auth/login",
                        json={"username": "backup_login", "password": "Passw0rd!123", "backup_code": code})
    assert again.status_code == 401
    assert again.json()["detail"] == "invalid_backup_code"

    # 容错：小写 + 去掉连字符也算同一枚（但已用掉，仍拒）
    loose = client.post("/api/auth/login",
                        json={"username": "backup_login", "password": "Passw0rd!123",
                              "backup_code": code.replace("-", "").lower()})
    assert loose.status_code == 401

    # 剩余枚数 = 7
    st = client.get("/api/auth/2fa/status", headers=h).json()
    assert st["backup_codes_remaining"] == 7
    assert st["step_up_required"] is True


def test_rotation_invalidates_old_unused_codes(client):
    h, secret = _user_with_2fa(client, "backup_rotate")
    first = client.post("/api/auth/2fa/backup-codes",
                        json={"totp": pyotp.TOTP(secret).now()}, headers=h).json()["codes"]
    second = client.post("/api/auth/2fa/backup-codes",
                         json={"totp": pyotp.TOTP(secret).now()}, headers=h).json()["codes"]
    r = client.post("/api/auth/login",
                    json={"username": "backup_rotate", "password": "Passw0rd!123", "backup_code": first[0]})
    assert r.status_code == 401, "旧码在轮换后必须失效"
    ok = client.post("/api/auth/login",
                     json={"username": "backup_rotate", "password": "Passw0rd!123", "backup_code": second[0]})
    assert ok.status_code == 200


def test_disable_clears_backup_codes(client):
    h, secret = _user_with_2fa(client, "backup_clear")
    codes = client.post("/api/auth/2fa/backup-codes",
                        json={"totp": pyotp.TOTP(secret).now()}, headers=h).json()["codes"]
    with get_conn() as conn:
        uid = conn.execute("SELECT id FROM users WHERE username='backup_clear'").fetchone()["id"]
        assert conn.execute("SELECT COUNT(*) FROM twofa_backup_codes WHERE user_id=?",
                            (uid,)).fetchone()[0] == 8

    client.post("/api/auth/2fa/disable", json={"code": pyotp.TOTP(secret).now()}, headers=h)
    with get_conn() as conn:
        left = conn.execute("SELECT COUNT(*) FROM twofa_backup_codes WHERE user_id=?", (uid,)).fetchone()[0]
    assert left == 0, "关闭 2FA 必须清空备份码"

    # 2FA 已关：普通密码即可登录，残留的 backup_code 字段不应成为后门
    r = client.post("/api/auth/login",
                    json={"username": "backup_clear", "password": "Passw0rd!123", "backup_code": codes[0]})
    assert r.status_code == 200
