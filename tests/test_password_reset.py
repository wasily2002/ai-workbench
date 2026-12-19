"""切片 4：找回密码 → 旧会话全吊销、旧密码失效、新密码可用。"""
from app.auth import hash_password
from app.db import get_conn


def _reset_user(username):
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if row:
            for table in ("user_roles", "user_sessions", "password_resets"):
                conn.execute(f"DELETE FROM {table} WHERE user_id=?", (row["id"],))
            conn.execute("DELETE FROM users WHERE id=?", (row["id"],))
            conn.commit()


def _user_with_email(client, username="reset_user", email="reset@example.com"):
    _reset_user(username)
    client.post("/api/auth/register", json={"username": username, "password": "OldPassw0rd!"})
    with get_conn() as conn:
        conn.execute("UPDATE users SET email=?, password_hash=? WHERE username=?",
                     (email, hash_password("OldPassw0rd!"), username))
        conn.execute("DELETE FROM password_resets WHERE user_id=(SELECT id FROM users WHERE username=?)", (username,))
        conn.commit()
    login = client.post("/api/auth/login", json={"username": username, "password": "OldPassw0rd!"})
    assert login.status_code == 200, login.text
    return login.json()["token"]


def test_password_reset_revokes_all_sessions(client):
    token = _user_with_email(client)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200

    req = client.post("/api/auth/reset-request", json={"email": "reset@example.com"}).json()
    dev_token = req.get("dev_token")
    assert dev_token, "本地（无 SMTP）必须回 dev_token 才能联调"

    bad = client.post("/api/auth/reset-confirm", json={"token": dev_token, "password": "short"})
    assert bad.status_code == 400

    ok = client.post("/api/auth/reset-confirm", json={"token": dev_token, "password": "NewPassw0rd!"})
    assert ok.status_code == 200 and ok.json()["ok"] is True

    # token 一次性
    again = client.post("/api/auth/reset-confirm", json={"token": dev_token, "password": "Another!123"})
    assert again.status_code == 400

    # 旧会话已被吊销
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401

    # 旧密码失效、新密码可用
    assert client.post("/api/auth/login", json={"username": "reset_user",
                                                "password": "OldPassw0rd!"}).status_code == 401
    new = client.post("/api/auth/login", json={"username": "reset_user", "password": "NewPassw0rd!"})
    assert new.status_code == 200


def test_reset_request_hides_unknown_email(client):
    r = client.post("/api/auth/reset-request", json={"email": "nobody@example.com"})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert "dev_token" not in r.json()
