"""R85：撤回投递的队列化与多跳转发（gossip）。

R84 的推送是同步的：撤链请求要等每个订阅者应答。订阅者一多，撤链被最慢的那个拖住，
而且只走一跳。R85 把投递挪进队列（重试 + 退避），并让收到的事件继续转发——
A 撤回能穿过 B 到 C，而 C 从未联系过 A。
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import entity, revpush
from app.db import get_conn
from app.main import app

client = TestClient(app)
A = {"X-User-Id": "1"}
B = {"X-User-Id": "2"}


class _Sink:
    def __init__(self):
        self.bodies: list[dict] = []
        sink = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                sink.bodies.append(json.loads(self.rfile.read(n) or b"{}"))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/hooks/revocation"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


def _clean_subs():
    subs = client.get("/api/entity/revocations/subscriptions", headers=B).json()["subscriptions"]
    for s in subs:
        client.delete(f"/api/entity/revocations/subscriptions/{s['id']}", headers=B)


def _setup(name):
    r = client.post("/api/entity", headers=A, json={
        "name": name, "kind": "object", "world_id": "w_r85",
        "capabilities": ["ping"], "visibility": "link",
        "state": {"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 1, "h": 2, "d": 1}},
    })
    assert r.status_code == 200, r.text
    did = r.json()["did"]
    observer = client.get("/api/entity/whoami", headers=B).json()["actor"]
    link = client.post(f"/api/entity/{did}/link", headers=A,
                       json={"to_did": observer, "world_id": "w_r85"}).json()
    rc = client.post(f"/api/entity/{did}/observe", headers=B,
                     json={"camera": {"pos": {"x": 0, "y": 1, "z": 0}, "yaw": 0, "fov_h": 60},
                           "occluders": [], "ttl": 120}).json()
    return did, link, rc


def test_revoke_returns_without_waiting_for_subscriber():
    """撤链不该被最慢的订阅者拖住：响应只表示"已入队"。"""
    try:
        dead = "http://10.255.255.1:9/none"        # 不可达地址，同步推会拖到超时
        client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:slow", "callback": dead})
        did, link, _ = _setup("r85-不等待")
        t0 = time.perf_counter()
        r = client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
        dt = (time.perf_counter() - t0) * 1000
        assert r.status_code == 200 and r.json()["queued"] >= 1
        assert dt < 500, f"撤链接口等了 {dt:.0f} ms，说明还在同步推"
        q = client.get("/api/entity/revocations/queue", headers=B).json()["queue"]
        assert q.get("pending", 0) >= 1
    finally:
        _clean_subs()


def test_drain_marks_done_and_subscription_ok():
    sink = _Sink()
    try:
        client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:peer", "callback": sink.url})
        did, link, _ = _setup("r85-队列成功")
        client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
        out = client.post("/api/entity/revocations/drain", headers=B).json()
        assert out["sent"] >= 1, out
        assert sink.bodies and sink.bodies[0]["event"]["link_id"] == link["link_id"]
        subs = client.get("/api/entity/revocations/subscriptions", headers=B).json()
        assert subs["subscriptions"][0]["last_push_ok"] == 1
    finally:
        sink.close()
        _clean_subs()


def test_failed_push_backs_off_then_gives_up():
    """失败要退避、要留痕；到 max_attempts 判 failed，但撤回结论不变。"""
    try:
        client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:dead", "callback": "http://127.0.0.1:9/none"})
        did, link, rc = _setup("r85-退避")
        client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
        for _ in range(6):
            with get_conn() as conn:
                conn.execute("UPDATE push_jobs SET max_attempts=2 WHERE status='pending'")
                conn.execute("UPDATE push_jobs SET next_at=datetime('now','-1 second')"
                             " WHERE status='pending'")
                conn.commit()
            client.post("/api/entity/revocations/drain", headers=B)
        with get_conn() as conn:
            row = conn.execute("SELECT status, attempts, last_error FROM push_jobs"
                               " ORDER BY id DESC LIMIT 1").fetchone()
        assert row["status"] == "failed" and row["attempts"] >= 2, dict(row)
        assert row["last_error"], "失败必须留错误码，否则运维无从判断"
        live = client.post("/api/entity/verify-live", json={"receipt": rc}).json()
        assert live["reason"] == "revoked"
    finally:
        _clean_subs()


def test_gossip_forwards_original_envelope():
    """多跳的关键：转发的是上游的**原始签名信封**，不是中继自己重签的。"""
    sink = _Sink()
    try:
        client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:third", "callback": sink.url})
        did, link, _ = _setup("r85-转发")
        client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
        with get_conn() as conn:
            payload = entity.revocation_payload(conn, link["link_id"])
        # 模拟"我是 B，收到 A 的事件"：本机先入一份对端的，再走 ingest 分支
        client.post("/api/entity/revocations/ingest", json={"event": payload})
        out = client.post("/api/entity/revocations/ingest", json={"event": payload}).json()
        assert out["new"] is False and out["forwarded"] == 0, out   # 重复事件不再扩散
        # 首次收到时会转发：清掉本地记录再试一次
        with get_conn() as conn:
            conn.execute("DELETE FROM foreign_revocations WHERE from_did=? AND link_id=?",
                         (payload["from_did"], payload["link_id"]))
            conn.execute("DELETE FROM push_jobs")
            conn.commit()
        out2 = client.post("/api/entity/revocations/ingest", json={"event": payload}).json()
        assert out2["new"] is True and out2["forwarded"] >= 1, out2
        client.post("/api/entity/revocations/drain", headers=B)
        assert sink.bodies, "转发必须真的投出去"
        got = sink.bodies[-1]["event"]
        assert got["signer"] == payload["signer"] and got["message"] == payload["message"]
    finally:
        sink.close()
        _clean_subs()


def test_queue_does_not_duplicate_same_ref_and_callback():
    with get_conn() as conn:
        conn.execute("DELETE FROM push_jobs")
        conn.commit()
        payload = {"from_did": "did:wb:e:x", "link_id": 999, "signer": "s", "message": "m"}
        first = revpush.enqueue(conn, payload, ["http://127.0.0.1:9/a"])
        second = revpush.enqueue(conn, payload, ["http://127.0.0.1:9/a"])
        assert first == 1 and second == 0, (first, second)


def test_namespaced_ref_keeps_two_nodes_apart():
    """两个节点各有一条 #7：队列的 ref 必须分开，否则一条的失败会盖掉另一条。"""
    with get_conn() as conn:
        conn.execute("DELETE FROM push_jobs")
        conn.commit()
        n1 = revpush.enqueue(conn, {"from_did": "did:wb:e:a", "link_id": 7},
                             ["http://127.0.0.1:9/a"])
        n2 = revpush.enqueue(conn, {"from_did": "did:wb:e:b", "link_id": 7},
                             ["http://127.0.0.1:9/a"])
        assert n1 == 1 and n2 == 1
