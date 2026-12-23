"""R87 投递层速率与自愈的实测：令牌桶、在飞峰值、死信上限。

用法
----
    set PYTHONPATH=D:\\wasily-work\\ai-workbench
    .venv\\Scripts\\python.exe scripts\\r87_backpressure.py --out eval\\results\\r87-backpressure.json

三个场景都是真的起一个本地回调服务器、真的发 HTTP，不是模拟：

  A. 速率扫描：24 条独立边，REVPUSH_RATE = 0 / 8 / 40，量耗尽时间与累计等待；
  B. 并发扫描：12 条 50 ms 的慢边，CONCURRENCY = 1 / 4 / 8，量总耗时与在飞峰值；
  C. 死信上限：一条永久死边，复活次数用尽后必须停手（不再进 pending）。
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WS = os.path.join(tempfile.gettempdir(), "wb-r87-bp")


def _boot(workspace: str):
    os.environ["WORKBENCH_WORKSPACE"] = workspace
    os.environ.setdefault("WORKBENCH_NODE_ID", "nodeR87Bp")
    os.environ.setdefault("COGNITION_WEB", "0")
    from app.db import apply_migrations
    apply_migrations()
    from app import revpush          # noqa: F401
    return revpush


class Sink:
    """可配延迟的回调服务器。路径带 ?e=N 就是一条独立的边。"""

    def __init__(self, delay: float = 0.0):
        self.hits = 0
        sink = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(n)
                sink.hits += 1
                if delay:
                    time.sleep(delay)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/hooks/revocation"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


def _clear(conn):
    conn.execute("DELETE FROM push_jobs")
    conn.commit()


def _seed(conn, revpush, base: str, n: int, tag: str):
    for i in range(n):
        revpush.enqueue(conn, {"from_did": f"did:wb:e:{tag}{i}", "link_id": i,
                               "signer": "s", "message": "m"},
                        [f"{base}?e={tag}{i}"])


def scenario_rate(revpush, conn, sink) -> dict:
    from app.db import get_conn
    out = {"edges": 24, "runs": []}
    old_conc = revpush.CONCURRENCY
    revpush.CONCURRENCY = 8
    try:
        for rate in (0, 8, 40):
            _clear(conn)
            _seed(conn, revpush, sink.base, 24, f"r{rate}")
            revpush._bucket.configure(rate, 4)
            revpush._bucket.reset()
            t0 = time.perf_counter()
            res = revpush.drain(conn, 64)
            dt = time.perf_counter() - t0
            st = revpush.stats()
            out["runs"].append({
                "rate": rate, "sent": res["sent"], "elapsed_ms": round(dt * 1000, 1),
                "edges_per_s": round(res["sent"] / dt, 1) if dt else None,
                "waited_ms": st["waited_ms"], "inflight_peak": st["inflight_peak"],
            })
        # 队列排空后不应残留
        assert conn.execute("SELECT COUNT(*) FROM push_jobs WHERE status='pending'"
                            ).fetchone()[0] == 0
    finally:
        revpush.CONCURRENCY = old_conc
        revpush._bucket.configure(0, 8)
    return out


def scenario_concurrency(revpush, conn) -> dict:
    out = {"edges": 12, "sink_delay_ms": 50, "runs": []}
    sink = Sink(delay=0.05)
    old_conc = revpush.CONCURRENCY
    try:
        for conc in (1, 4, 8):
            _clear(conn)
            _seed(conn, revpush, sink.base, 12, f"c{conc}")
            revpush.CONCURRENCY = conc
            revpush._bucket.configure(0, 8)
            revpush._bucket.reset()
            t0 = time.perf_counter()
            res = revpush.drain(conn, 64)
            dt = time.perf_counter() - t0
            st = revpush.stats()
            out["runs"].append({
                "concurrency": conc, "sent": res["sent"],
                "elapsed_ms": round(dt * 1000, 1), "inflight_peak": st["inflight_peak"],
                # 下界：正好 12/conc 轮 × 50 ms（忽略建连抖动）
                "theoretical_ms": round((12 / conc) * 50, 1),
            })
    finally:
        revpush.CONCURRENCY = old_conc
        sink.close()
    return out


def scenario_dead(revpush, conn) -> dict:
    out = {"cap": 2, "rounds": []}
    _clear(conn)
    revpush.enqueue(conn, {"from_did": "did:wb:e:permanent", "link_id": 1,
                           "signer": "s", "message": "m"}, ["http://127.0.0.1:9/gone"])
    conn.execute("UPDATE push_jobs SET max_attempts=1, next_at=datetime('now','-1 second')")
    conn.commit()
    revpush.drain(conn, 8)
    for rnd in range(1, 4):
        revived = revpush.revive_failed(conn, older_than=0, max_revives=out["cap"])
        row = conn.execute("SELECT status, attempts, revive_count FROM push_jobs").fetchone()
        out["rounds"].append({"round": rnd, "revived": revived, "status": row["status"],
                              "revive_count": row["revive_count"]})
        if revived:
            conn.execute("UPDATE push_jobs SET max_attempts=1,"
                         " next_at=datetime('now','-1 second')")
            conn.commit()
            revpush.drain(conn, 8)
    out["dead"] = revpush.dead_count(conn)
    out["stopped"] = out["dead"] == 1
    _clear(conn)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", default=WS)
    ap.add_argument("--out", default="eval/results/r87-backpressure.json")
    args = ap.parse_args(argv)

    revpush = _boot(os.path.abspath(args.workspace))
    from app.db import get_conn

    sink = Sink()
    try:
        with get_conn() as conn:
            rep = {"kind": "r87-backpressure",
                   "env": {"rate_sweep": scenario_rate(revpush, conn, sink),
                           "concurrency_sweep": scenario_concurrency(revpush, conn),
                           "dead_letter_cap": scenario_dead(revpush, conn)}}
    finally:
        sink.close()

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=1)
    print(json.dumps(rep["env"], ensure_ascii=False, indent=1))
    print(f"-> {out}")
    ok = all(r["sent"] == 24 for r in rep["env"]["rate_sweep"]["runs"]) \
        and all(r["sent"] == 12 for r in rep["env"]["concurrency_sweep"]["runs"]) \
        and rep["env"]["dead_letter_cap"]["stopped"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
