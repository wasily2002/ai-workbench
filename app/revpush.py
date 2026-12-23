"""R85：撤回事件的投递层——队列、重试、转发（gossip）。

R84 的推送是同步的：撤链请求里直接把事件 POST 给每一个订阅者。订阅者一多，
撤链接口的耗时就等于"最慢那个订阅者的耗时"。而且它只走一跳：C 订阅 B 时，
A 撤回 B 并不会让 C 知道。

这一层解决三件事：
  1. **队列**：撤链只负责入队并立刻返回，投递由后台线程按 `next_at` 排期；
  2. **重试**：失败按 attempts 退避（5s × 次数），到 max_attempts 判 failed，错误留档；
  3. **转发**：某个事件首次落本地后，继续推给本节点的订阅者——于是 A 撤回能穿过 B 到 C，
     而 C 从未联系过 A。

投递内容永远是**原始签名的信封**：中间节点不重签、不改字段，所以 C 拿到的仍是 A 的签名，
"谁撤回的"不会被中继改成 B。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request

WORKER_INTERVAL = float(os.getenv("REVPUSH_INTERVAL", "1.0"))
POST_TIMEOUT = float(os.getenv("REVPUSH_TIMEOUT", "1.5"))

_worker_thread: threading.Thread | None = None
_stop = threading.Event()


def _now_sql() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def enqueue(conn, payload: dict, callbacks: list[str] | None = None) -> int:
    """把一个已签名的信封排进投递队列（每个回调一条 job）。返回入队条数。

    `callbacks` 不给就用本机订阅表；给的话用于"转发"场景（转发给订阅我的人，
    但投递的仍是上游节点的原始信封）。
    """
    from app import entity
    if callbacks is None:
        callbacks = [s["callback"] for s in entity.sub_list(conn)]
    if not callbacks:
        return 0
    ref = f"{payload.get('from_did')}:{payload.get('link_id')}"
    body = json.dumps({"event": payload}, ensure_ascii=False)
    n = 0
    for cb in callbacks:
        # 同一回调、同一条事件不重复排队（重试由 attempts 管，而不是靠重复入队）
        dup = conn.execute("SELECT id FROM push_jobs WHERE ref=? AND callback=?"
                           " AND status IN ('pending','done')", (ref, cb)).fetchone()
        if dup:
            continue
        conn.execute("INSERT INTO push_jobs(ref, callback, payload_json) VALUES (?,?,?)",
                     (ref, cb, body))
        n += 1
    conn.commit()
    return n


def _post(callback: str, body: str) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(callback, data=body.encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=POST_TIMEOUT) as resp:
            if 200 <= resp.status < 300:
                return True, ""
            return False, f"http_{resp.status}"
    except Exception as e:
        return False, type(e).__name__


def drain(conn, limit: int = 20) -> dict:
    """把到期的 job 投一遍。成功的标 done，失败的退避并累加 attempts。"""
    rows = conn.execute(
        "SELECT * FROM push_jobs WHERE status='pending' AND next_at <= ?"
        " ORDER BY id LIMIT ?", (_now_sql(), int(limit))).fetchall()
    ok = failed = 0
    for r in rows:
        good, err = _post(r["callback"], r["payload_json"])
        if good:
            conn.execute("UPDATE push_jobs SET status='done', attempts=attempts+1,"
                         " updated_at=? WHERE id=?", (_now_sql(), r["id"]))
            _mark_sub(conn, r["callback"], True, "")
            ok += 1
        else:
            attempts = int(r["attempts"]) + 1
            status = "failed" if attempts >= int(r["max_attempts"]) else "pending"
            # 退避：5s × 已失败次数（本机不跑 cron，够用且可观测）
            nxt = time.strftime("%Y-%m-%d %H:%M:%S",
                                time.localtime(time.time() + 5 * attempts))
            conn.execute("UPDATE push_jobs SET status=?, attempts=?, next_at=?, last_error=?,"
                         " updated_at=? WHERE id=?",
                         (status, attempts, nxt, err, _now_sql(), r["id"]))
            _mark_sub(conn, r["callback"], False, err)
            failed += 1
    conn.commit()
    return {"sent": ok, "failed": failed, "due": len(rows)}


def _mark_sub(conn, callback: str, ok: bool, err: str) -> None:
    conn.execute("UPDATE node_subs SET last_push_at=?, last_push_ok=?, last_error=?"
                 " WHERE callback=?", (_now_sql(), 1 if ok else 0, err, callback))


def pending_count(conn) -> dict:
    rows = conn.execute("SELECT status, COUNT(*) AS n FROM push_jobs GROUP BY status").fetchall()
    return {r["status"]: r["n"] for r in rows}


def gossip(conn, payload: dict) -> int:
    """把一条**别人的**撤回事件转发给本节点的订阅者（原始信封不动）。

    这就是多跳：A 撤回 → A 推给 B → B 落本地并转发 → C 收到，而 C 从未联系过 A。
    """
    return enqueue(conn, payload)


def drain_forever(stop: threading.Event) -> None:
    from app.db import get_conn
    while not stop.is_set():
        try:
            with get_conn() as conn:
                drain(conn)
        except Exception:
            pass                                    # 队列本身不能把进程带崩
        stop.wait(WORKER_INTERVAL)


def start_worker() -> threading.Thread | None:
    """后台投递线程（幂等）。ASGI 的 lifespan 里调一次即可。"""
    global _worker_thread
    if _worker_thread and _worker_thread.is_alive():
        return _worker_thread
    _stop.clear()
    t = threading.Thread(target=drain_forever, args=(_stop,), daemon=True,
                         name="revpush-worker")
    t.start()
    _worker_thread = t
    return t


def stop_worker() -> None:
    _stop.set()
