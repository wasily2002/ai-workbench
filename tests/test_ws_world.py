"""切片 6：世界实时通道 `/ws/world/{world_id}` —— 两个客户端互见。"""
import pytest
from starlette.websockets import WebSocketDisconnect

from app.config import settings


@pytest.fixture(autouse=True)
def _no_token(monkeypatch):
    monkeypatch.setattr(settings, "WORKBENCH_API_TOKEN", "")


def test_two_clients_see_each_other(client):
    with client.websocket_connect("/ws/world/w-demo") as a:
        j = a.receive_json()
        assert j["type"] == "join" and j["clients"] == 1 and j["client_id"] >= 1
        with client.websocket_connect("/ws/world/w-demo") as b:
            assert b.receive_json()["clients"] == 2
            assert a.receive_json()["clients"] == 2

            b.send_json({"x": 1.5, "y": -2, "anim": "wave"})
            got = a.receive_json()
            assert got["type"] == "state" and got["x"] == 1.5 and got["anim"] == "wave"
            assert isinstance(got["from"], int) and got["from"] >= 1

            # 非 JSON 文本不炸，包成 raw 转发
            a.send_text("这次真的不是 json")
            raw = b.receive_json()
            assert raw["type"] == "state" and raw["raw"] == "这次真的不是 json"
    # 都离开后房间清空
    assert client.get("/api/ws/rooms").json()["rooms"] == []


def test_token_guard_rejects_wrong_token(client, monkeypatch):
    monkeypatch.setattr(settings, "WORKBENCH_API_TOKEN", "secret-1")
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/world/w-x?token=wrong"):
            pass
    assert exc.value.code == 4401


def test_session_ticket_must_match_world(client):
    w = client.post("/api/worlds", json={"world_id": "w-ticket", "name": "票世界"}).json()
    s = client.post("/api/stream/sessions", json={"world_id": w["world_id"], "ttl_minutes": 5}).json()
    with client.websocket_connect(f"/ws/world/{w['world_id']}?session={s['token']}") as ws:
        assert ws.receive_json()["type"] == "join"

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/world/another-world?session={s['token']}"):
            pass
    assert exc.value.code == 4403


def test_closed_session_cannot_connect(client):
    w = client.post("/api/worlds", json={"world_id": "w-closed", "name": "关门"}).json()
    s = client.post("/api/stream/sessions", json={"world_id": w["world_id"]}).json()
    client.post(f"/api/stream/sessions/{s['token']}/close", json={})
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/ws/world/{w['world_id']}?session={s['token']}"):
            pass
    assert exc.value.code == 4403
