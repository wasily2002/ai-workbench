"""R86：投递层的可扩展性——并发扇出、批量合并、死信重投。

R85 的队列是串行的：一轮里一条边一条边地投。订阅者一多，撤链本身没事（只入队），
但"事件多久能到所有订阅者"会随订阅者数线性变长；坏边还要各占一个超时。
断边也不自愈——failed 就永久 failed。

三条守卫对应三件事：
  1. 并发 ≠ 乱序写库：HTTP 出去并发，状态回来串行收敛；
  2. 批量 = 一次握手投多条，但单条格式必须逐字节兼容 R84/R85；
  3. 死信能重投：对端维护几分钟回来，事件还追得上。
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from app import entity, revpush
from app.db import get_conn
from app.main import app

client = TestClient(app)
A = {"X-User-Id": "1"}
B = {"X-User-Id": "2"}


class _Sink:
    """记录收到的每一次请求体（不合并、不去重），用于验证批量语义。"""

    def __init__(self, delay: float = 0.0):
        self.bodies: list[dict] = []
        sink = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                sink.bodies.append(json.loads(self.rfile.read(n) or b"{}"))
                if delay:
                    time.sleep(delay)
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
        "name": name, "kind": "object", "world_id": "w_r86",
        "capabilities": ["ping"], "visibility": "link",
        "state": {"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 1, "h": 2, "d": 1}},
    })
    did = r.json()["did"]
    observer = client.get("/api/entity/whoami", headers=B).json()["actor"]
    link = client.post(f"/api/entity/{did}/link", headers=A,
                       json={"to_did": observer, "world_id": "w_r86"}).json()
    return did, link


def _clear_jobs():
    with get_conn() as conn:
        conn.execute("DELETE FROM push_jobs")
        conn.commit()


def test_batch_merges_same_edge_into_one_request():
    """同一订阅者的多条到期事件合并成一次 POST，且接收端能一次吃下。"""
    sink = _Sink()
    try:
        client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:peer", "callback": sink.url})
        _clear_jobs()
        payloads = [{"from_did": f"did:wb:e:b{i}", "link_id": i, "signer": "s", "message": "m"}
                    for i in range(3)]
        with get_conn() as conn:
            for p in payloads:
                revpush.enqueue(conn, p, [sink.url])
        out = client.post("/api/entity/revocations/drain", headers=B).json()
        assert out["sent"] == 3, out
        assert len(sink.bodies) == 1, f"应该一次握手投 3 条，实际发了 {len(sink.bodies)} 次"
        got = sink.bodies[0]
        assert "events" in got and len(got["events"]) == 3
        assert [e["link_id"] for e in got["events"]] == [0, 1, 2]
    finally:
        sink.close()
        _clean_subs()
        _clear_jobs()


def test_single_event_keeps_legacy_wire_format():
    """只有一条时仍然是 {"event": …}——R84/R85 的节点不该被这一步挤掉。"""
    sink = _Sink()
    try:
        client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:peer", "callback": sink.url})
        _clear_jobs()
        with get_conn() as conn:
            revpush.enqueue(conn, {"from_did": "did:wb:e:one", "link_id": 1,
                                   "signer": "s", "message": "m"}, [sink.url])
        client.post("/api/entity/revocations/drain", headers=B)
        assert len(sink.bodies) == 1 and "event" in sink.bodies[0]
        assert "events" not in sink.bodies[0]
    finally:
        sink.close()
        _clean_subs()
        _clear_jobs()


def test_batch_limit_is_respected():
    """BATCH 是上限而不是目标：多出来的留在队列，下一轮再投，不丢。"""
    sink = _Sink()
    old = revpush.BATCH
    try:
        client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:peer", "callback": sink.url})
        _clear_jobs()
        revpush.BATCH = 2
        with get_conn() as conn:
            for i in range(5):
                revpush.enqueue(conn, {"from_did": "did:wb:e:c", "link_id": i,
                                       "signer": "s", "message": "m"}, [sink.url])
        first = client.post("/api/entity/revocations/drain", headers=B).json()
        assert first["sent"] == 2, first
        rounds = 1
        while True:
            out = client.post("/api/entity/revocations/drain", headers=B).json()
            if not out["due"]:
                break
            rounds += 1
            assert rounds < 8
        assert sum(len(b.get("events", [b.get("event")])) for b in sink.bodies) == 5
    finally:
        revpush.BATCH = old
        sink.close()
        _clean_subs()
        _clear_jobs()


def test_fanout_is_concurrent_not_serial():
    """8 条坏边各占一个 1.5 s 超时：串行要 12 s，并发应在 3 s 内收工。"""
    dead = [f"http://10.255.255.1:9/none{i}" for i in range(8)]
    _clear_jobs()
    with get_conn() as conn:
        for i, cb in enumerate(dead):
            revpush.enqueue(conn, {"from_did": "did:wb:e:dead", "link_id": i,
                                   "signer": "s", "message": "m"}, [cb])
    t0 = time.perf_counter()
    out = client.post("/api/entity/revocations/drain?limit=64", headers=B).json()
    dt = time.perf_counter() - t0
    assert out["failed"] == 8, out
    assert dt < 3.0 * revpush.POST_TIMEOUT, f"8 条边用了 {dt:.1f} s，看起来还在串行"
    # 状态仍然逐条落库：失败要留痕，不能被并发吞掉
    with get_conn() as conn:
        rows = conn.execute("SELECT status, last_error FROM push_jobs").fetchall()
    assert len(rows) == 8 and all(r["last_error"] for r in rows)
    _clear_jobs()


def test_dead_letter_gets_revived_and_delivered():
    """断边不自愈是 R85 的已知缺口：冷却够了必须能重投，而且要真的投到。"""
    _clear_jobs()
    with get_conn() as conn:
        revpush.enqueue(conn, {"from_did": "did:wb:e:revive", "link_id": 7,
                               "signer": "s", "message": "m"}, ["http://127.0.0.1:9/gone"])
    for _ in range(6):
        with get_conn() as conn:
            conn.execute("UPDATE push_jobs SET max_attempts=1, next_at=datetime('now','-1 second')")
            conn.commit()
        client.post("/api/entity/revocations/drain", headers=B)
    with get_conn() as conn:
        assert conn.execute("SELECT status FROM push_jobs").fetchone()["status"] == "failed"
        # 冷却窗给 0 秒：立刻可复活
        assert revpush.revive_failed(conn, older_than=0) == 1
        row = conn.execute("SELECT status, attempts FROM push_jobs").fetchone()
        assert row["status"] == "pending" and row["attempts"] == 0
    # 对面回来了：改成活的回调再投一次
    sink = _Sink()
    try:
        with get_conn() as conn:
            conn.execute("UPDATE push_jobs SET callback=?, next_at=datetime('now','-1 second')",
                         (sink.url,))
            conn.commit()
        out = client.post("/api/entity/revocations/drain", headers=B).json()
        assert out["sent"] == 1 and sink.bodies, out
    finally:
        sink.close()
        _clear_jobs()


def test_batch_ingest_accepts_many_and_reports_per_item():
    """接收端的批量口：逐条落库，坏一条不退整批。"""
    did1, link1 = _setup("r86-批量1")
    did2, link2 = _setup("r86-批量2")
    for link in (link1, link2):
        client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    with get_conn() as conn:
        p1 = entity.revocation_payload(conn, link1["link_id"])
    bad = dict(p1); bad["link_id"] = 999999; bad["message"] = "tampered"
    r = client.post("/api/entity/revocations/ingest", json={"events": [p1, bad]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["count"] == 2 and out["ok"] is False
    assert out["items"][0].get("ok") is not False and out["items"][1].get("ok") is False
    # 空批次必须拒，而不是静默成功
    assert client.post("/api/entity/revocations/ingest", json={}).status_code == 422
