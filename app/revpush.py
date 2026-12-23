"""R85/R86：撤回事件的投递层——队列、重试、转发（gossip）、并发扇出、批量合并、死信重投。

R84 的推送是同步的：撤链请求里直接把事件 POST 给每一个订阅者。订阅者一多，
撤链接口的耗时就等于"最慢那个订阅者的耗时"。而且它只走一跳：C 订阅 B 时，
A 撤回 B 并不会让 C 知道。

这一层解决六件事：
  1. **队列**：撤链只负责入队并立刻返回，投递由后台线程按 `next_at` 排期；
  2. **重试**：失败按 attempts 退避（5s × 次数），到 max_attempts 判 failed，错误留档；
  3. **转发**：某个事件首次落本地后，继续推给本节点的订阅者——于是 A 撤回能穿过 B 到 C，
     而 C 从未联系过 A；
  4. **并发扇出**（R86）：一个回调一条边、最多 `CONCURRENCY` 条边同时在飞，边与边之间不排队。
     串行时 50 个订阅者各 1.5 s 超时 = 75 s 才排完；并发后同样的坏情况约 19 s，好情况线性缩短；
  5. **批量合并**（R86）：同一个回调到期多条事件时合并成一次 POST（`{"events": [...]}`），
     而不是"一条事件一次握手"。扇出大、事件密时省的是建连与验签次数；
  6. **死信重投**（R86）：断边不自愈是 R85 明知的一处缺口。`failed` 的 job 不再进垃圾堆，
     冷却 `REVIVE_AFTER` 后复位为 pending 再投一轮——发送方自己扛住"对面只是暂时不在"。

投递内容永远是**原始签名的信封**：中间节点不重签、不改字段，所以 C 拿到的仍是 A 的签名，
"谁撤回的"不会被中继改成 B。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

WORKER_INTERVAL = float(os.getenv("REVPUSH_INTERVAL", "1.0"))
POST_TIMEOUT = float(os.getenv("REVPUSH_TIMEOUT", "1.5"))
# R86：一轮投递最多处理多少条 job（防止一轮卡太久，轮询节奏被单轮吃光）
FANOUT = int(os.getenv("REVPUSH_FANOUT", "64"))
# R86：同时在飞的边的上限。1 = 退回 R85 的串行行为（对照用）
CONCURRENCY = max(1, int(os.getenv("REVPUSH_CONCURRENCY", "8")))
# R86：同一回调一次最多合并多少条事件。1 = 不合并
BATCH = max(1, int(os.getenv("REVPUSH_BATCH", "16")))
# R86：failed 的 job 冷却多久后复位重投（秒）
REVIVE_AFTER = float(os.getenv("REVPUSH_REVIVE", "300"))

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


def _batch_body(rows) -> str:
    """一条合一条。单条仍发 `{"event": …}`，与 R84/R85 的线上格式逐字节兼容；
    多条发 `{"events": [...]}`，接收端两种都认（见 `entity_api.post_revocation_event`）。"""
    events = []
    for r in rows:
        try:
            events.append(json.loads(r["payload_json"])["event"])
        except Exception:
            continue
    if not events:
        return ""
    if len(events) == 1:
        return json.dumps({"event": events[0]}, ensure_ascii=False)
    return json.dumps({"events": events}, ensure_ascii=False)


def _post_group(callback: str, rows) -> tuple[bool, str]:
    body = _batch_body(rows)
    if not body:
        return False, "bad_payload"
    return _post(callback, body)


def _apply(conn, rows, good: bool, err: str) -> tuple[int, int]:
    """把一次边的结果写回队列。成功整组 done，失败整组退避。返回 (ok, failed) 条数。

    一组一提交：绝不把"正在等对面 HTTP"的时间和写事务重叠——那是 R86 实测出来的真 bug
    （串行 8 条死边时事务开了 12 s，同进程的登录请求被饿到 `database is locked`）。
    """
    if good:
        for r in rows:
            conn.execute("UPDATE push_jobs SET status='done', attempts=attempts+1,"
                         " updated_at=? WHERE id=?", (_now_sql(), r["id"]))
        _mark_sub(conn, rows[0]["callback"], True, "")
        conn.commit()
        return len(rows), 0
    failed = 0
    for r in rows:
        attempts = int(r["attempts"]) + 1
        status = "failed" if attempts >= int(r["max_attempts"]) else "pending"
        # 退避：5s × 已失败次数（本机不跑 cron，够用且可观测）
        nxt = time.strftime("%Y-%m-%d %H:%M:%S",
                            time.localtime(time.time() + 5 * attempts))
        conn.execute("UPDATE push_jobs SET status=?, attempts=?, next_at=?, last_error=?,"
                     " updated_at=? WHERE id=?",
                     (status, attempts, nxt, err, _now_sql(), r["id"]))
        failed += 1
    _mark_sub(conn, rows[0]["callback"], False, err)
    conn.commit()
    return 0, failed


def drain(conn, limit: int | None = None) -> dict:
    """把到期的 job 投一遍。

    按回调分组（同一订阅者一次可以吃多条），组内合并到 `BATCH` 条，组间按
    `CONCURRENCY` 并发。写库仍然串行——HTTP 出去并发，状态回来收敛，避免多线程同时写 SQLite。
    """
    limit = int(limit or FANOUT)
    rows = conn.execute(
        "SELECT * FROM push_jobs WHERE status='pending' AND next_at <= ?"
        " ORDER BY id LIMIT ?", (_now_sql(), limit)).fetchall()
    # 立刻结束读事务：后面的 HTTP 可能耗时到秒级，绝不能让它挂在事务里
    conn.commit()
    if not rows:
        return {"sent": 0, "failed": 0, "due": 0, "edges": 0}

    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["callback"], []).append(r)
    # 每个回调最多 BATCH 条（多出来的留在队列里，下一轮再投）
    tasks = [(cb, items[:BATCH]) for cb, items in groups.items()]

    ok = failed = 0
    if len(tasks) == 1 or CONCURRENCY == 1:
        for cb, items in tasks:
            good, err = _post_group(cb, items)
            a, b = _apply(conn, items, good, err)
            ok += a
            failed += b
    else:
        with ThreadPoolExecutor(max_workers=min(CONCURRENCY, len(tasks))) as ex:
            results = list(ex.map(lambda t: (t[0], t[1], *_post_group(t[0], t[1])), tasks))
        for cb, items, good, err in results:
            a, b = _apply(conn, items, good, err)
            ok += a
            failed += b
    conn.commit()
    return {"sent": ok, "failed": failed, "due": len(rows), "edges": len(tasks)}

def _mark_sub(conn, callback: str, ok: bool, err: str) -> None:
    conn.execute("UPDATE node_subs SET last_push_at=?, last_push_ok=?, last_error=?"
                 " WHERE callback=?", (_now_sql(), 1 if ok else 0, err, callback))


def revive_failed(conn, older_than: float | None = None) -> int:
    """死信重投：failed 的 job 冷却够了就复位成 pending。

    R85 明知"断边不自愈"——对端只是维护了几分钟，事件就永久停在 failed。
    这里把"重试"的时间尺度从 5 次×几秒拉长到"可配的冷却窗"，让发送方自己扛住短暂离线；
    真正的补洞仍靠 `since_seq` 增量拉，两条路一起才叫自愈。
    """
    older_than = REVIVE_AFTER if older_than is None else float(older_than)
    cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - older_than))
    cur = conn.execute("UPDATE push_jobs SET status='pending', attempts=0, next_at=?,"
                       " updated_at=? WHERE status='failed' AND updated_at <= ?",
                       (_now_sql(), _now_sql(), cutoff))
    conn.commit()
    return cur.rowcount or 0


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
    last_revive = 0.0
    while not stop.is_set():
        try:
            with get_conn() as conn:
                drain(conn)
                # 死信复位不必每轮都做，一分钟一次足够（临界值 60 s 远小于 REVIVE_AFTER 的默认 300 s）
                now = time.time()
                if now - last_revive > 60:
                    last_revive = now
                    revive_failed(conn)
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
