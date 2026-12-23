"""R87：投递层的速率与自愈边界——令牌桶、在飞峰值、死信上限、定向复位。

R86 把"同时几条边在飞"（并发位）和"一次握手投几条"（批量）做完了，
但两件事仍然没答案：

  1. **速率**：并发位管不住发件频率。8 个并发位配 0.2 s 的回调，一秒照样打 40 个连接，
     对端与中间代理看到的是突发流量。R87 用全局令牌桶补上"每秒几次"；
  2. **无限重生**：`failed` 的 job 每冷却窗复活一次、失败一次，永久空转还吃 FANOUT 预算。
     R87 给每条 job 记 `revive_count`，用尽判 `dead`；并支持 `ref` 定向放出单条。

默认 `REVPUSH_RATE=0` 不限速，行为与 R86 一致——限速是显式打开的，不是偷改行为。
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from app import revpush
from app.db import get_conn
from app.main import app

client = TestClient(app)
B = {"X-User-Id": "2"}


class _Sink:
    """可配延迟的回调端：用来观察在飞峰值与限速后的总耗时。"""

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


def _clear_jobs():
    with get_conn() as conn:
        conn.execute("DELETE FROM push_jobs")
        conn.commit()


def _seed(n: int, callback: str, tag: str = "a", distinct: bool = False):
    """distinct=True 时每条 job 用一个不同的回调 URL（= 不同的边），否则会合并成一条边。"""
    with get_conn() as conn:
        for i in range(n):
            cb = f"{callback}?e={tag}{i}" if distinct else callback
            revpush.enqueue(conn, {"from_did": f"did:wb:e:{tag}{i}", "link_id": i,
                                   "signer": "s", "message": "m"}, [cb])


def _limit(rate: float, burst: int = 1):
    revpush._bucket.configure(rate, burst)


def _unlimit():
    revpush._bucket.configure(0, 8)


def test_token_bucket_sets_the_rate_not_just_concurrency():
    """6 条边、限速 20/s：总耗时不可能低于 (6-1)/20 = 0.25 s，且统计里要有等待。"""
    sink = _Sink()
    old_conc = revpush.CONCURRENCY
    try:
        _clear_jobs()
        _seed(6, sink.url, distinct=True)
        revpush.CONCURRENCY = 6           # 并发位全开：限速只能来自令牌桶
        _limit(20, 1)
        before = revpush.stats()["waited_ms"]
        t0 = time.perf_counter()
        out = client.post("/api/entity/revocations/drain?limit=64", headers=B).json()
        dt = time.perf_counter() - t0
        waited = revpush.stats()["waited_ms"] - before
        assert out["sent"] == 6, out
        assert dt >= 0.25, f"限速 20/s 投 6 条只用了 {dt:.3f} s，令牌桶没生效"
        assert waited >= 200, f"等了 {waited:.0f} ms，低于预期"
    finally:
        revpush.CONCURRENCY = old_conc
        _unlimit()
        sink.close()
        _clear_jobs()


def test_rate_zero_is_identical_to_r86():
    """默认不限速：同样的 6 条边不该有任何等待，也不该被拖慢。"""
    sink = _Sink()
    try:
        _clear_jobs()
        _seed(6, sink.url, distinct=True)
        _unlimit()
        before = revpush.stats()["waited_ms"]
        t0 = time.perf_counter()
        out = client.post("/api/entity/revocations/drain?limit=64", headers=B).json()
        dt = time.perf_counter() - t0
        assert out["sent"] == 6, out
        assert revpush.stats()["waited_ms"] == before, "不限速时不该进等待分支"
        assert dt < 3.0, f"不限速却用了 {dt:.2f} s"
    finally:
        sink.close()
        _clear_jobs()


def test_inflight_peak_never_exceeds_concurrency():
    """并发位是真上限：12 条慢边，在飞峰值不得超过 CONCURRENCY。"""
    sink = _Sink(delay=0.08)
    old_conc = revpush.CONCURRENCY
    try:
        _clear_jobs()
        revpush.CONCURRENCY = 3
        revpush._bucket.reset()
        _seed(12, sink.url, tag="b", distinct=True)
        with get_conn() as conn:
            conn.execute("UPDATE push_jobs SET next_at=datetime('now','-1 second')")
            conn.commit()
        out = client.post("/api/entity/revocations/drain?limit=64", headers=B).json()
        stats = revpush.stats()
        assert out["sent"] == 12, out
        assert 1 <= stats["inflight_peak"] <= 3, stats
        assert stats["inflight"] == 0, "回来后计数没收干净，下一轮会误判"
    finally:
        revpush.CONCURRENCY = old_conc
        sink.close()
        _clear_jobs()


def _fail_one(ref_tag: str, link_id: int = 1):
    """造一条已经 failed 的 job（对面是个关掉的端口）。"""
    with get_conn() as conn:
        revpush.enqueue(conn, {"from_did": ref_tag, "link_id": link_id,
                               "signer": "s", "message": "m"},
                        ["http://127.0.0.1:9/gone"])
        conn.execute("UPDATE push_jobs SET max_attempts=1,"
                     " next_at=datetime('now','-1 second')")
        conn.commit()
    client.post("/api/entity/revocations/drain?limit=64", headers=B)


def test_dead_letter_is_capped_and_stays_dead():
    """永久死边不能无限重生：复活次数用尽 → dead，再复位也不动它。"""
    _clear_jobs()
    try:
        _fail_one("did:wb:e:capped")
        with get_conn() as conn:
            assert conn.execute("SELECT status FROM push_jobs").fetchone()["status"] == "failed"
            revived = revpush.revive_failed(conn, older_than=0, max_revives=0)
            row = conn.execute("SELECT status, revive_count FROM push_jobs").fetchone()
            assert revived == 0, "上限 0 时不该复活任何一条"
            assert row["status"] == "dead", row
            # 已判死的不会被下一轮再捞起来
            assert revpush.revive_failed(conn, older_than=0, max_revives=3) == 0
            assert revpush.dead_count(conn) == 1
    finally:
        _clear_jobs()


def test_revive_count_increments_until_cap():
    """复活上限是"次数"而不是布尔：同一轮里先复活、用尽再判死。"""
    _clear_jobs()
    try:
        _fail_one("did:wb:e:count")
        with get_conn() as conn:
            assert revpush.revive_failed(conn, older_than=0, max_revives=2) == 1
            assert conn.execute("SELECT revive_count FROM push_jobs").fetchone()[0] == 1
            # 又失败了一次，再复活
            conn.execute("UPDATE push_jobs SET status='failed', attempts=1,"
                         " updated_at=datetime('now','-10 seconds')")
            conn.commit()
            assert revpush.revive_failed(conn, older_than=0, max_revives=2) == 1
            assert conn.execute("SELECT revive_count FROM push_jobs").fetchone()[0] == 2
            # 第三次：次数用尽 → dead
            conn.execute("UPDATE push_jobs SET status='failed', attempts=1,"
                         " updated_at=datetime('now','-10 seconds')")
            conn.commit()
            assert revpush.revive_failed(conn, older_than=0, max_revives=2) == 0
            assert conn.execute("SELECT status FROM push_jobs").fetchone()["status"] == "dead"
    finally:
        _clear_jobs()


def test_revive_can_target_one_ref():
    """定向复位：只放出指定的那一条，别的死信继续躺着。"""
    _clear_jobs()
    try:
        _fail_one("did:wb:e:target-a", 1)
        _fail_one("did:wb:e:target-b", 2)
        with get_conn() as conn:
            assert conn.execute("SELECT COUNT(*) FROM push_jobs WHERE status='failed'"
                                ).fetchone()[0] == 2
            revived = revpush.revive_failed(conn, older_than=0, max_revives=3,
                                            ref="did:wb:e:target-a:1")
            assert revived == 1
            rows = {r["ref"]: r["status"] for r in
                    conn.execute("SELECT ref, status FROM push_jobs").fetchall()}
            assert rows["did:wb:e:target-a:1"] == "pending"
            assert rows["did:wb:e:target-b:2"] == "failed"
    finally:
        _clear_jobs()


def test_queue_endpoint_reports_dead_and_stats():
    """运维口径：队列端点必须能看见 dead 与限速状态，否则判死的消息等于消失。"""
    _clear_jobs()
    try:
        _fail_one("did:wb:e:queue")
        with get_conn() as conn:
            revpush.revive_failed(conn, older_than=0, max_revives=0)
        out = client.get("/api/entity/revocations/queue", headers=B).json()
        assert out["dead"] == 1, out
        assert out["queue"].get("dead") == 1, out["queue"]
        assert {"rate", "burst", "inflight_peak"} <= set(out["stats"]), out["stats"]
        assert out["jobs"] and "revive_count" in out["jobs"][0]
    finally:
        _clear_jobs()
