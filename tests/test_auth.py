"""P1-5：注册 / 登录 / 会话 / 失败锁定。"""
import uuid


def _user():
    return "u" + uuid.uuid4().hex[:8]


def test_register_login_me(client):
    name = _user()
    r = client.post("/api/auth/register", json={"username": name, "password": "Passw0rd!"})
    assert r.status_code == 200
    r = client.post("/api/auth/login", json={"username": name, "password": "Passw0rd!"})
    assert r.status_code == 200
    token = r.json()["token"]
    me = client.get("/api/auth/me", headers={"Authorization": "Bearer " + token})
    assert me.status_code == 200
    assert me.json()["username"] == name


def test_lockout_after_failed_attempts(client):
    name = _user()
    client.post("/api/auth/register", json={"username": name, "password": "Passw0rd!"})
    for _ in range(5):
        client.post("/api/auth/login", json={"username": name, "password": "wrong-pass"})
    r = client.post("/api/auth/login", json={"username": name, "password": "Passw0rd!"})
    assert r.status_code == 423
    assert r.json()["detail"] == "account_locked"
