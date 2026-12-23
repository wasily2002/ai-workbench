"""R88：撤回事件的中继（revocation relay）与长轮询客户端——把"可达性"从拓扑里解耦出去。

为什么要有这一层
----------------
R84–R87 的投递都是 **push**：发件方直接 POST 到订阅者的回调 URL。这在同一台机器
（甚至同一局域网）上很漂亮，实测也证明了 241 ms 铺满、坏边 99× 隔离。但它有一个
没被写进任何一节的前提——**我能找到你**。真实部署里：

  * 家用机 / 办公机在 NAT 后，没有公网入站；
  * 云侧入站要单独放行端口，运维与安全都要审批；
  * R87 实测就是双向都不通（本机 NAT + 云侧未放行）。

于是 R87 只能证明"签名在别人机器上仍然算数"（密码学层），回答不了"多久到"
（时延层）。这一层把方向反过来：

    发件方 --publish--> [中继] <--long-poll-- 收件方

两端都只**出站**。NAT 对出站是友好的，所以这条路在拓扑上是通的，而且中继可以
放在任何一端能访问的地方（云、内网、朋友的机器）。代价是：中继成为可用性单点。

> 命名说明：`app/relay.py` 是更早一轮的世界事件 / DHT 中继（前缀 `/api/relay/`），
> 与撤回无关。本模块是**撤回专用**的第二个中继，前缀 `/api/revrelay/`，两套东西
> 不共用表、不共用游标——混在一起会让"谁在转发什么"变得不可审计。

中继的信任面
------------
**中继不是节点，不持有任何私钥，不重签、不改字段。** 它只按 `seq` 排队原始签名
信封，收到方拿到后仍走 `entity.ingest_revocation()` 验签——所以中继被替换或被
篡改，验签那一关会失败；中继想伪造"某人撤回了某事"，签不出来。这与 §3.1 的
观测准入公理一致：谁说的，由签名决定，不由介质决定。

三条工程约束（都是 R86 那个真 bug 的延伸）
------------------------------------------
1. **长轮询不许占着写事务**：每次等待都新开连接、只读、立刻结束；
2. **去重按 ref**（`from_did:link_id`）：同一事件重复 publish 只占一个 seq；
3. **游标单调**：收件方只有"读到哪了"，没有"谁订阅了谁"——中继因此学不到关系图。
"""
from __future__ import annotations

import json
import os
import threading
import urllib.request

# 中继侧：保留最近多少条（超出的按 seq 从旧到新删）。0 = 不清理。
RELAY_MAX = int(os.getenv("RELAY_MAX", "5000"))
# 客户端：单次 long-poll 最多挂多久（秒）；服务端还会再压一次上限
RELAY_WAIT = float(os.getenv("RELAY_WAIT", "20"))
# 客户端：一次拉多少条
RELAY_LIMIT = int(os.getenv("RELAY_LIMIT", "128"))
# 客户端：拉取失败后的退避基数（秒），指数退避到 30 s
RELAY_BACKOFF = float(os.getenv("RELAY_BACKOFF", "1.0"))
# 服务端：单次 long-poll 允许挂多久（防止被当成免费长连接池）
RELAY_MAX_WAIT = float(os.getenv("RELAY_MAX_WAIT", "30"))

_stop = threading.Event()
_thread: threading.Thread | None = None

# 同进程唤醒：中继的 publish 与 poll 通常落在同一个 uvicorn 进程里，所以一次 publish
# 可以**立刻**把挂着的 poll 叫醒，而不是等下一次试探。跨进程（多 worker）时退回到
# 试探粒度——那只是慢一点，不影响正确性。
_cond = threading.Condition()
_ver = 0


def notify() -> None:
    """有事件入队：唤醒本进程内所有等待中的 poll。"""
    global _ver
    with _cond:
        _ver += 1
        _cond.notify_all()


def wait_change(timeout: float) -> bool:
    """等一次入队通知；返回是否真的被叫醒（超时返回 False）。"""
    global _ver
    with _cond:
        v = _ver
        return _cond.wait_for(lambda: _ver != v, max(0.0, float(timeout))) or _ver != v


def _ref(payload: dict) -> str:
    return f"{payload.get('from_did')}:{payload.get('link_id')}"


# ---------------- 中继侧（部署在中继节点上） ----------------

def publish(conn, payload: dict) -> dict:
    """收一条原始签名信封。**不验签**是刻意的：中继不该持有信任判断。

    形状不对（没有 from_did / signature）直接拒——中继至少要能排队。
    """
    if not isinstance(payload, dict) or payload.get("type") != "revocation":
        return {"ok": False, "reason": "bad_payload"}
    if not payload.get("signature") or not payload.get("from_did"):
        return {"ok": False, "reason": "unsigned"}
    ref = _ref(payload)
    row = conn.execute("SELECT seq FROM relay_events WHERE ref=?", (ref,)).fetchone()
    if row:
        return {"ok": True, "seq": int(row["seq"]), "dup": True}
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    cur = conn.execute(
        "INSERT INTO relay_events(from_did, link_id, ref, payload_json) VALUES (?,?,?,?)",
        (payload["from_did"], int(payload.get("link_id") or 0), ref, body))
    conn.commit()
    seq = int(cur.lastrowid)
    notify()
    return {"ok": True, "seq": seq, "dup": False, "pruned": prune(conn)}


def fetch(conn, since: int, limit: int = 128) -> list[dict]:
    """按 seq 取 `since` 之后的事件（不含 since 本身），升序。"""
    rows = conn.execute(
        "SELECT seq, from_did, link_id, payload_json FROM relay_events"
        " WHERE seq > ? ORDER BY seq LIMIT ?", (int(since), int(limit))).fetchall()
    out = []
    for r in rows:
        try:
            payload = json.loads(r["payload_json"])
        except Exception:
            continue
        out.append({"seq": int(r["seq"]), "event": payload})
    return out


def head(conn) -> int:
    if not _has_relay_table(conn):
        return 0
    row = conn.execute("SELECT COALESCE(MAX(seq),0) AS s FROM relay_events").fetchone()
    return int(row["s"] if row else 0)


def prune(conn, keep: int | None = None) -> int:
    keep = RELAY_MAX if keep is None else int(keep)
    if keep <= 0:
        return 0
    cur = conn.execute(
        "DELETE FROM relay_events WHERE seq <= (SELECT COALESCE(MAX(seq),0) - ?"
        " FROM relay_events)", (keep,))
    if cur.rowcount:
        conn.commit()
    return cur.rowcount or 0


def _has_relay_table(conn) -> bool:
    """R92：迁移 103 没应用时 `/api/revrelay/stats` 会 500（no such table）。

    统计是只读观测，缺表的事实应该**如实显示成「没装中继」**，而不是把面板打黑。
    """
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='relay_events'"
        ).fetchone()
        return bool(row)
    except Exception:
        return False


def stats(conn) -> dict:
    if not _has_relay_table(conn):
        return {"events": 0, "head": 0, "keep": RELAY_MAX, "ready": False,
                "reason": "relay_events 不存在（迁移 103 未应用）"}
    row = conn.execute("SELECT COUNT(*) AS n, COALESCE(MAX(seq),0) AS s"
                       " FROM relay_events").fetchone()
    return {"events": int(row["n"]), "head": int(row["s"]), "keep": RELAY_MAX, "ready": True}


# ---------------- 收件方侧（跑在 NAT 后面的节点上） ----------------

def cursor_get(conn) -> int:
    try:
        row = conn.execute("SELECT seq FROM relay_cursor WHERE id=1").fetchone()
    except Exception:  # 迁移 103 未应用：当作「还没读到任何东西」
        return 0
    return int(row["seq"]) if row else 0


def cursor_set(conn, seq: int) -> None:
    conn.execute("INSERT INTO relay_cursor(id, seq, updated_at) VALUES (1,?,datetime('now'))"
                 " ON CONFLICT(id) DO UPDATE SET seq=excluded.seq,"
                 " updated_at=excluded.updated_at", (int(seq),))
    conn.commit()


def relay_callback() -> str | None:
    """本节点该往哪个中继投递（未配置 `RELAY_URL` 就返回 None）。

    刻意复用 `push_jobs`：中继在投递层就是一个**订阅者**，只不过它的回调地址是
    publish 端点，而且它的线上格式和普通投递逐字节一样（`{"event": …}`）。这样
    重试、退避、批量合并、令牌桶、死信全部自动继承，不需要第二套队列。
    """
    base = (os.getenv("RELAY_URL") or "").strip()
    return f"{base.rstrip('/')}/api/revrelay/publish" if base else None


def poll_once(base: str, since: int, wait: float | None = None,
              limit: int | None = None, timeout: float | None = None) -> dict:
    """向中继挂一次 long-poll。`wait` 是服务端最多挂多久；HTTP 超时要略大于它。"""
    wait = RELAY_WAIT if wait is None else float(wait)
    limit = RELAY_LIMIT if limit is None else int(limit)
    url = (f"{base.rstrip('/')}/api/revrelay/poll?since={int(since)}"
           f"&wait={wait}&limit={limit}")
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=(timeout or wait + 10)) as resp:
        return json.loads(resp.read() or b"{}")


def publish_to(base: str, payload: dict, timeout: float = 5.0) -> dict:
    body = json.dumps({"event": payload}, ensure_ascii=False).encode()
    req = urllib.request.Request(f"{base.rstrip('/')}/api/revrelay/publish", data=body,
                                 method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"{}")


def apply_batch(conn, events: list[dict], trust: dict | None = None) -> dict:
    """把从中继拿到的事件落本地，并按 §6.11 的规则继续转发给本节点的订阅者。

    返回 `{new, dup, forwarded, bad}`。`bad` 是验签失败/形状不对的条数——中继给的
    东西一律当"不可信输入"处理，这与 push 路径完全一致。
    """
    from app import entity, revpush
    new = dup = forwarded = bad = 0
    for ev in events:
        try:
            out = entity.ingest_revocation(conn, ev, trust=trust)
        except entity.EntityError:
            bad += 1
            continue
        if out.get("new"):
            new += 1
            forwarded += revpush.gossip(conn, ev)
        else:
            dup += 1
    return {"new": new, "dup": dup, "forwarded": forwarded, "bad": bad}


def poll_forever(base: str | None, stop: threading.Event) -> None:
    """后台收件循环：long-poll → 落库 → 转发 → 存游标。

    失败指数退避到 30 s：中继挂了不该让节点空转打满 CPU，也不该让游标乱跳。
    """
    if not base:
        return
    from app.db import get_conn
    backoff = RELAY_BACKOFF
    while not stop.is_set():
        events: list = []
        try:
            with get_conn() as conn:
                since = cursor_get(conn)
            out = poll_once(base, since)
            events = out.get("events") or []
            if events:
                with get_conn() as conn:
                    from app import entity
                    t = entity.trust_map(conn)
                    apply_batch(conn, events, trust=t if t else None)
                    cursor_set(conn, int(out.get("cursor") or since))
            backoff = RELAY_BACKOFF
        except Exception:
            stop.wait(backoff)
            backoff = min(max(backoff, 0.5) * 2, 30.0)
            continue
        if not events:
            stop.wait(0.2)                       # 服务端提前返回（无事件）时别打空转


def start_worker(base: str | None = None) -> threading.Thread | None:
    base = base if base is not None else os.getenv("RELAY_URL", "")
    if not base:
        return None
    global _thread
    if _thread and _thread.is_alive():
        return _thread
    _stop.clear()
    t = threading.Thread(target=poll_forever, args=(base, _stop), daemon=True,
                         name="revrelay-client")
    t.start()
    _thread = t
    return t


def stop_worker() -> None:
    _stop.set()
