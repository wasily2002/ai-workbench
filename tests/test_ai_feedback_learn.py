"""R40：👍/👎 回流进进化层（样本 → 重建路由 / 缺口）。"""
import io

import pytest

from app import ai_copilot, evolve
from app.db import get_conn


def _mk_turn(client, text, headers):
    s = client.post("/api/ai/sessions", json={}, headers=headers).json()
    client.post(f"/api/ai/sessions/{s['id']}/stream", json={"text": text}, headers=headers)
    rows = client.get(f"/api/ai/sessions/{s['id']}", headers=headers).json()["messages"]
    return s["id"], rows


def test_upvote_captures_sample_and_rebuilds(client):
    h = {"X-User-Id": "1"}
    sid, rows = _mk_turn(client, "算力积分还剩多少 R40A", h)
    reply = [m for m in rows if m["role"] == "assistant"][-1]
    tools = ((reply.get("meta") or {}).get("tools") or [])
    assert tools, "这句话应该能规划出工具"

    r = client.post(f"/api/ai/messages/{reply['id']}/feedback", json={"score": 1}, headers=h).json()
    assert r["feedback"] == 1
    learn = r["learn"]
    assert learn["captured"] + learn.get("confirmed", 0) >= 1
    assert "routes" in learn

    with get_conn() as conn:
        row = conn.execute("SELECT text, tool, ok, source FROM evolve_samples "
                           "WHERE source='feedback' ORDER BY id DESC LIMIT 1").fetchone()
    assert row["ok"] == 1 and row["source"] == "feedback"
    assert row["tool"] == tools[0]["tool"]


def test_downvote_captures_negative(client):
    h = {"X-User-Id": "1"}
    sid, rows = _mk_turn(client, "工作台里有什么 R40B", h)
    reply = [m for m in rows if m["role"] == "assistant"][-1]
    r = client.post(f"/api/ai/messages/{reply['id']}/feedback", json={"score": -1}, headers=h).json()
    assert r["feedback"] == -1
    assert r["learn"]["captured"] + r["learn"].get("confirmed", 0) >= 1
    with get_conn() as conn:
        row = conn.execute("SELECT ok FROM evolve_samples WHERE source='feedback' AND ok=0 "
                           "ORDER BY id DESC LIMIT 1").fetchone()
    assert row and row["ok"] == 0


def test_cancel_does_not_learn(client):
    h = {"X-User-Id": "1"}
    sid, rows = _mk_turn(client, "读一下 README.md R40C", h)
    reply = [m for m in rows if m["role"] == "assistant"][-1]
    before = evolve.stats()
    r = client.post(f"/api/ai/messages/{reply['id']}/feedback", json={"score": 0}, headers=h).json()
    assert "learn" not in r
    assert evolve.stats().get("samples", before.get("samples")) == before.get("samples")


def test_learn_can_be_disabled(client):
    h = {"X-User-Id": "1"}
    sid, rows = _mk_turn(client, "定位 22.5431 114.0579 R40D", h)
    reply = [m for m in rows if m["role"] == "assistant"][-1]
    r = client.post(f"/api/ai/messages/{reply['id']}/feedback",
                    json={"score": 1, "learn": False}, headers=h).json()
    assert r["feedback"] == 1 and "learn" not in r


def test_duplicate_upvote_not_double_counted(client):
    h = {"X-User-Id": "1"}
    sid, rows = _mk_turn(client, "算力积分 R40E", h)
    reply = [m for m in rows if m["role"] == "assistant"][-1]
    first = client.post(f"/api/ai/messages/{reply['id']}/feedback", json={"score": 1}, headers=h).json()
    assert first["learn"]["captured"] + first["learn"].get("confirmed", 0) >= 1
    second = client.post(f"/api/ai/messages/{reply['id']}/feedback", json={"score": 1}, headers=h).json()
    assert second["learn"]["captured"] == 0 and second["learn"].get("confirmed", 0) == 0        # 同一句同一工具只学一次


def test_feedback_bad_score_and_missing(client):
    h = {"X-User-Id": "1"}
    assert client.post("/api/ai/messages/1/feedback", json={"score": 5}, headers=h).status_code == 400
    assert client.post("/api/ai/messages/99999999/feedback", json={"score": 1}, headers=h).status_code == 404
