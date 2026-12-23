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
  7. **全局令牌桶**（R87）：并发位管"同时几条边在飞"，管不了"每秒发几次"。`REVPUSH_RATE`
     给的是速率上限，`REVPUSH_BURST` 给的是允许的瞬时突发；默认 0 = 不限速。
  8. **死信上限与定向复位**（R87）：`revive_count` 超 `REVPUSH_MAX_REVIVES` 判 `dead`，
     永久死边不再每冷却窗空转吃预算；`ref=` 定向放出单条。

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
# R87：全局令牌桶速率（次/秒）。0 = 不限速，行为与 R86 一致
RATE = float(os.getenv("REVPUSH_RATE", "0"))
# R87：令牌桶容量（允许的瞬时突发次数）
BURST = max(1, int(os.getenv("REVPUSH_BURST", "8")))
# R87：同一条 job 最多被复活几次，超过判 dead（永久死边不再空转）
MAX_REVIVES = max(0, int(os.getenv("REVPUSH_MAX_REVIVES", "3")))

_worker_thread: threading.Thread | None = None
_stop = threading.Event()
_wake = threading.Event()          # R88：入队即刻唤醒投递线程


class _Bucket:
    """全局令牌桶：所有边共享一个发件速率。

    R86 的 `CONCURRENCY` 管的是"同一瞬间几条边在飞"（保护自己的线程与 fd），
    管不了"每秒发几次"：8 个并发位配 0.2 s 的回调，一秒照样打 40 个连接，
    对端和中间代理看到的是突发流量。速率与并发是两件事，这里补上速率那一半。

    `RATE=0`（默认）不限速，行为与 R86 逐字节一致；只有显式配置才生效。
    """

    def __init__(self, rate: float, burst: int):
        self.rate = max(0.0, float(rate))
        self.burst = max(1, int(burst))
        self._tokens = float(self.burst)
        self._last = time.monotonic()
        self._lock = threading.Lock()
        self.sent = 0
        self.failed = 0
        self.waited_ms = 0.0
        self.inflight = 0
        self.inflight_peak = 0

    def configure(self, rate: float, burst: int | None = None) -> None:
        with self._lock:
            self.rate = max(0.0, float(rate))
            if burst is not None:
                self.burst = max(1, int(burst))
            self._tokens = float(self.burst)
            self._last = time.monotonic()

    def _refill_locked(self) -> None:
        now = time.monotonic()
        if self.rate > 0:
            self._tokens = min(self.burst, self._tokens + (now - self._last) * self.rate)
        self._last = now

    def take(self) -> float:
        """取一个令牌；不够就等。返回等待毫秒数（限速生效时才有非零）。"""
        if self.rate <= 0:
            return 0.0
        t0 = time.monotonic()
        while True:
            with self._lock:
                self._refill_locked()
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    waited = (time.monotonic() - t0) * 1000
                    self.waited_ms += waited
                    return waited
                need = (1.0 - self._tokens) / self.rate
            time.sleep(min(max(need, 0.001), 0.5))

    def enter(self) -> None:
        with self._lock:
            self.inflight += 1
            self.inflight_peak = max(self.inflight_peak, self.inflight)

    def leave(self, good: bool) -> None:
        with self._lock:
            self.inflight -= 1
            if good:
                self.sent += 1
            else:
                self.failed += 1

    def reset(self) -> None:
        """把统计口径清零（测试与压测用；不碰队列状态、不碰令牌）。"""
        with self._lock:
            self.sent = 0
            self.failed = 0
            self.waited_ms = 0.0
            self.inflight_peak = self.inflight

    def stats(self) -> dict:
        with self._lock:
            return {"rate": self.rate, "burst": self.burst,
                    "tokens": round(self._tokens, 3),
                    "edges_sent": self.sent, "edges_failed": self.failed,
                    "inflight": self.inflight, "inflight_peak": self.inflight_peak,
                    "waited_ms": round(self.waited_ms, 1)}


_bucket = _Bucket(RATE, BURST)


def stats() -> dict:
    """投递层的实时状态：速率、令牌余量、在飞峰值、累计耗时。排障与压测都用这一个口径。"""
    return _bucket.stats()


def _now_sql() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def enqueue(conn, payload: dict, callbacks: list[str] | None = None) -> int:
    """把一个已签名的信封排进投递队列（每个回调一条 job）。返回入队条数。

    `callbacks` 不给就用本机订阅表；给的话用于"转发"场景（转发给订阅我的人，
    但投递的仍是上游节点的原始信封）。
    """
    from app import entity, revrelay
    if callbacks is None:
        callbacks = [s["callback"] for s in entity.sub_list(conn)]
        # R88：配置了 RELAY_URL 的节点，中继就是一个额外订阅者——NAT 后面的对端
        # 入站不可达，但能自己去中继长轮询。未配置时这一行是 None，行为与 R87 一致。
        relay_cb = revrelay.relay_callback()
        if relay_cb and relay_cb not in callbacks:
            callbacks.append(relay_cb)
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
    if n:
        wake()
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


def _send(callback: str, rows) -> tuple[bool, str]:
    """发一条边：先过全局令牌桶（限速），再记在飞计数。并发与速率分开管。"""
    _bucket.take()
    _bucket.enter()
    try:
        good, err = _post_group(callback, rows)
    except Exception as e:                          # 线程池里任何异常都不能让整轮丢状态
        good, err = False, type(e).__name__
    finally:
        _bucket.leave(good)
    return good, err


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
            good, err = _send(cb, items)
            a, b = _apply(conn, items, good, err)
            ok += a
            failed += b
    else:
        with ThreadPoolExecutor(max_workers=min(CONCURRENCY, len(tasks))) as ex:
            results = list(ex.map(lambda t: (t[0], t[1], *_send(t[0], t[1])), tasks))
        for cb, items, good, err in results:
            a, b = _apply(conn, items, good, err)
            ok += a
            failed += b
    conn.commit()
    return {"sent": ok, "failed": failed, "due": len(rows), "edges": len(tasks)}

def _mark_sub(conn, callback: str, ok: bool, err: str) -> None:
    conn.execute("UPDATE node_subs SET last_push_at=?, last_push_ok=?, last_error=?"
                 " WHERE callback=?", (_now_sql(), 1 if ok else 0, err, callback))


def revive_failed(conn, older_than: float | None = None, max_revives: int | None = None,
                  ref: str | None = None) -> int:
    """死信重投：failed 的 job 冷却够了就复位成 pending。返回复活条数。

    R85 明知"断边不自愈"——对端只是维护了几分钟，事件就永久停在 failed。
    R86 把"重试"的时间尺度从 5 次×几秒拉长到可配的冷却窗。

    R87 补两处 R86 明知的问题：
      - **无限重生**：一条永久死边（对面域名都没了）会每冷却窗复活一次、失败一次，
        永久空转还吃掉 FANOUT 预算。现在每条 job 记 `revive_count`，超过
        `max_revives`（默认 3）直接判 `dead`，不再自动复活；
      - **只能全量复位**：现在可以给 `ref`（`from_did:link_id`）定向放出某一条，
        排障时不用把整张表的死信都吵醒。

    判死与复活是同一事务里的两步，先判死再复活，不会同一条既 dead 又 pending。
    """
    older_than = REVIVE_AFTER if older_than is None else float(older_than)
    cap = MAX_REVIVES if max_revives is None else max(0, int(max_revives))
    cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - older_than))
    where = "status='failed' AND updated_at <= ?"
    args: list = [cutoff]
    if ref:
        where += " AND ref=?"
        args.append(ref)
    conn.execute(f"UPDATE push_jobs SET status='dead', updated_at=? WHERE {where}"
                 f" AND COALESCE(revive_count,0) >= ?", [_now_sql(), *args, cap])
    cur = conn.execute(f"UPDATE push_jobs SET status='pending', attempts=0,"
                       f" revive_count=COALESCE(revive_count,0)+1, next_at=?, updated_at=?"
                       f" WHERE {where}", [_now_sql(), _now_sql(), *args])
    conn.commit()
    return cur.rowcount or 0


def dead_count(conn) -> int:
    """被判死的条数：需要人看一眼（或定向复位）才会再动。"""
    row = conn.execute("SELECT COUNT(*) AS n FROM push_jobs WHERE status='dead'").fetchone()
    return int(row["n"] if row else 0)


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
        # R88：入队会立刻叫醒这一轮，所以"撤回 → 出发"不再白等一个 WORKER_INTERVAL；
        # 没有新活儿时才睡满间隔（退避中的 job 由 next_at 自己把关）。
        _wake.wait(WORKER_INTERVAL)
        _wake.clear()


def wake() -> None:
    """有新 job 入队：让投递线程马上跑一轮（空闲时它就是睡着的）。"""
    _wake.set()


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
