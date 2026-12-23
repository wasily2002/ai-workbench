"""R86：投递层可扩展性实测——并发扇出、批量合并、死信重投。

R85 的队列是串行的。撤链本身不受影响（只入队），但"事件多久铺满所有订阅者"
随订阅者数线性增长，坏边每条独占一个超时。本轮把边并发起来、把同边多条合并、
把 dead letter 拿出来重投。这个脚本量三件事：

  A. 扇出规模：1 / 10 / 50 个活着订阅者，从撤链到全部收到的墙钟时间；
  B. 坏边：1 活 + 7 死，串行 vs 并发（每条死边吃满 REVPUSH_TIMEOUT）；
  C. 批量：10 条事件打给 1 个订阅者，握手次数 BATCH=1 vs 16；
  D. 死信：一条边永久失败 → 对面回来 → revive → 真的收到。

用法：python scripts/r86_fanout.py
输出：eval/results/r86-fanout.json
"""
import json
import os
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
BASE = "http://127.0.0.1:8013"          # 每个场景换端口，见 _next_port()
HOME = r"D:\tmp-wb\node86"
OUT = os.path.join(ROOT, "eval", "results", "r86-fanout.json")
_port_seq = [8020]


def _next_port():
    """每个场景换一个全新端口。

    Windows 上 uvicorn 默认 SO_REUSEADDR：旧进程刚 kill 时端口可能还没真松，
    新进程也能绑上，于是请求随机打到正在关闭的旧进程——表现为莫名的 500。
    换端口比"等端口松开"更确定。
    """
    global BASE
    _port_seq[0] += 1
    port = _port_seq[0]
    BASE = f"http://127.0.0.1:{port}"
    return port


def call(method, path, body=None, token=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {BASE + path} -> {e.code} {e.read()[:200]!r}")


def migrate():
    os.makedirs(HOME, exist_ok=True)
    env = {**os.environ, "WORKBENCH_WORKSPACE": HOME}
    subprocess.run([PY, "-c", "from app.db import apply_migrations; apply_migrations(verbose=False)"],
                   cwd=ROOT, env=env, check=True)


class Sinks:
    """一组本地回调服务；`dead=True` 的那些只睡觉不回答，用来模拟满超时的坏边。"""

    def __init__(self, n, dead=0, delay=0.0):
        self.n = n
        self.dead = dead
        self.hits = [[] for _ in range(n)]
        self.servers = []
        sink = self

        def make(i):
            class H(BaseHTTPRequestHandler):
                def do_POST(self):
                    n_bytes = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n_bytes) or b"{}")
                    if delay:
                        time.sleep(delay)
                    if i < dead:
                        time.sleep(5)          # 比客户端超时长，制造一次真正的超时
                        return
                    sink.hits[i].append(time.perf_counter())
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"ok":true}')

                def log_message(self, *a):
                    pass

            return H

        for i in range(n):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make(i))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.servers.append(srv)
        self.urls = [f"http://127.0.0.1:{s.server_address[1]}/api/entity/revocations/ingest"
                     for s in self.servers]

    def all_hit_at(self, expect_per_sink=1):
        live = range(self.dead, self.n)          # 前 dead 个是坏边，本来就不该收到
        ts = [self.hits[i][-1] for i in live if len(self.hits[i]) >= expect_per_sink]
        return max(ts) if len(ts) == len(live) else None

    def close(self):
        for s in self.servers:
            s.shutdown()


def wait_port_free(timeout=20.0):
    """等上一个进程把端口松开再起下一个。

    不这么做的话，新进程可能还没真绑定，`/api/health` 的 200 是**旧进程**回的，
    后面的请求就打在正在关闭的进程上，表现为莫名的 500。
    """
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        try:
            call("GET", "/api/health", timeout=1)
            time.sleep(0.3)
        except Exception:
            return True
    return False


def start_node(concurrency, batch, timeout_s=1.5):
    wait_port_free()
    port = _next_port()
    env = {**os.environ, "WORKBENCH_WORKSPACE": HOME, "COGNITION_WEB": "0",
           "REVPUSH_INTERVAL": "0.2", "REVPUSH_TIMEOUT": str(timeout_s),
           "REVPUSH_CONCURRENCY": str(concurrency), "REVPUSH_BATCH": str(batch),
           "REVPUSH_REVIVE": "0"}
    log = open(os.path.join(HOME, f"uv86-c{concurrency}-b{batch}-{port}.log"), "wb")
    p = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                          "--port", str(port)], cwd=ROOT, env=env, stdout=log, stderr=log)
    for _ in range(120):
        if p.poll() is not None:
            break
        try:
            if call("GET", "/api/health", timeout=2):
                time.sleep(0.8)                      # 确认不是"刚要退出"的瞬间
                return p
        except Exception:
            time.sleep(0.5)
    p.kill()
    raise SystemExit("8013 起不来，见 " + HOME)


def kill_node(p):
    p.kill()
    try:
        p.wait(timeout=10)
    except Exception:
        pass
    wait_port_free()


def reset_queue():
    """清空投递队列与订阅表。

    同一工作区跑多个场景时，上一场景留下的 pending/failed 会占满一次 drain 的预算
    （FANOUT 条），新场景的 job 排队等下一轮——这会让时延数字看起来莫名其妙地"很快"
    （因为计数里混着旧 job）。每场景清一次，量到的才是本场景的。
    """
    subprocess.run([PY, "-c",
                    "from app.db import get_conn\n"
                    "with get_conn() as c:\n"
                    "    c.execute('DELETE FROM push_jobs')\n"
                    "    c.execute('DELETE FROM node_subs')\n"
                    "    c.commit()"], cwd=ROOT, env={**os.environ, "WORKBENCH_WORKSPACE": HOME})


def whoami_token(tag):
    for name, pw in ((f"o{tag}", "r86-pass-123"), (f"v{tag}", "r86-pass-123")):
        try:
            call("POST", "/api/auth/register", {"username": name, "password": pw})
        except Exception:
            pass
    return (call("POST", "/api/auth/login", {"username": f"o{tag}", "password": "r86-pass-123"})["token"],
            call("POST", "/api/auth/login", {"username": f"v{tag}", "password": "r86-pass-123"})["token"])


def make_links(tok_o, tok_v, prefix, n):
    """造 n 条「拥有 → 观察者」的链，返回 link_id 列表（撤链就是逐个 revoke）。"""
    actor_v = call("GET", "/api/entity/whoami", token=tok_v)["actor"]
    ids = []
    for i in range(n):
        ent = call("POST", "/api/entity", {"name": f"{prefix}-{i}", "kind": "object",
                                          "world_id": "w_r86", "visibility": "link",
                                          "capabilities": ["ping"],
                                          "state": {"pose": {"x": i, "y": 0, "z": -10},
                                                    "size": {"w": 1, "h": 1, "d": 1}}}, tok_o)
        lk = call("POST", f"/api/entity/{ent['did']}/link",
                  {"to_did": actor_v, "world_id": "w_r86"}, tok_o)
        ids.append(lk["link_id"])
    return ids


def clear_subs(tok):
    for s in call("GET", "/api/entity/revocations/subscriptions", token=tok)["subscriptions"]:
        call("DELETE", f"/api/entity/revocations/subscriptions/{s['id']}", token=tok)


def subscribe(tok, urls):
    for i, u in enumerate(urls):
        call("POST", "/api/entity/revocations/subscribe",
             {"node_did": f"did:wb:sink{i}", "callback": u}, tok)


def wait_drained(expect, t0, token, timeout=120.0):
    """等队列把 expect 条都处理完（done + failed）。返回墙钟毫秒。"""
    while time.perf_counter() - t0 < timeout:
        q = call("GET", "/api/entity/revocations/queue", token=token)["queue"]
        if (q.get("done", 0) + q.get("failed", 0)) >= expect:
            return (time.perf_counter() - t0) * 1000.0
        time.sleep(0.1)
    return None


def wait_failed(n, t0, token, timeout=120.0):
    """等 n 条边各自吃到第一次失败（只测"第一遍扇出"的墙钟，不含后续重试）。"""
    while time.perf_counter() - t0 < timeout:
        q = call("GET", "/api/entity/revocations/queue", token=token)["queue"]
        if q.get("failed", 0) >= n:
            return (time.perf_counter() - t0) * 1000.0
        time.sleep(0.1)
    return None


def scenario_fanout(n_live, concurrency, batch, n_dead=0, delay=0.0):
    """一次完整的「订阅 → 撤链 → 排空」；返回时延指标。"""
    p = start_node(concurrency, batch)
    try:
        tok_o, tok_v = whoami_token(f"f{n_live}{n_dead}{concurrency}{batch}{int(time.time()) % 9999}")
        reset_queue()
        links = make_links(tok_o, tok_v, "r86", 1)
        sinks = Sinks(n_live, dead=n_dead, delay=delay)
        try:
            subscribe(tok_o, sinks.urls)
            t0 = time.perf_counter()
            r = call("POST", f"/api/entity/links/{links[0]}/revoke", {}, tok_o)
            revoke_ms = (time.perf_counter() - t0) * 1000.0
            # 坏边场景只看"活的那条何时收到"：7 条死边还在退避重试，把它们算进时延没有意义
            if n_dead:
                # 串行时活边要排到队尾，得等——所以这里要轮询，而不是一拍就取
                deadline = time.perf_counter() + 120
                while time.perf_counter() < deadline and sinks.all_hit_at(1) is None:
                    time.sleep(0.05)
                drained_ms = None
            else:
                drained_ms = wait_drained(n_live, t0, tok_o)
            hit = sinks.all_hit_at(1)
            return {"live": n_live, "dead": n_dead, "concurrency": concurrency, "batch": batch,
                    "revoke_ms": round(revoke_ms, 1), "queued": r.get("queued"),
                    "drained_ms": None if drained_ms is None else round(drained_ms, 1),
                    "all_arrived_ms": None if hit is None else round((hit - t0) * 1000.0, 1)}
        finally:
            sinks.close()
    finally:
        kill_node(p)


def scenario_batch(n_events, batch):
    """n 条事件打给同 1 个订阅者：握手次数应当被 batch 压下来。"""
    p = start_node(8, batch)
    try:
        tok_o, tok_v = whoami_token(f"b{n_events}{batch}{int(time.time()) % 9999}")
        reset_queue()
        links = make_links(tok_o, tok_v, "r86b", n_events)
        sinks = Sinks(1)
        try:
            subscribe(tok_o, sinks.urls)
            t0 = time.perf_counter()
            for lid in links:
                call("POST", f"/api/entity/links/{lid}/revoke", {}, tok_o)
            drained_ms = wait_drained(n_events, t0, tok_o)
            return {"events": n_events, "batch": batch, "requests": len(sinks.hits[0]),
                    "drained_ms": None if drained_ms is None else round(drained_ms, 1)}
        finally:
            sinks.close()
    finally:
        kill_node(p)


def scenario_revive():
    """死信重投：一条边永久失败 → 对面回来 → revive → 真的收到。"""
    p = start_node(8, 16)
    try:
        tok_o, tok_v = whoami_token(f"rv{int(time.time()) % 9999}")
        reset_queue()
        links = make_links(tok_o, tok_v, "r86r", 1)
        subscribe(tok_o, ["http://127.0.0.1:9/dead"])          # 死地址
        t0 = time.perf_counter()
        call("POST", f"/api/entity/links/{links[0]}/revoke", {}, tok_o)
        # 把它打到 failed（默认 5 次退避太慢，直接改库加速，只为验证 revive 语义）
        subprocess.run([PY, "-c",
                        "from app.db import get_conn\n"
                        "with get_conn() as c:\n"
                        "    c.execute('UPDATE push_jobs SET max_attempts=1, next_at=datetime(\\'now\\',\\'-1 second\\')')\n"
                        "    c.commit()"], cwd=ROOT, env={**os.environ, "WORKBENCH_WORKSPACE": HOME})
        wait_drained(1, t0, tok_o, timeout=30)
        q = call("GET", "/api/entity/revocations/queue", token=tok_o)["queue"]
        failed_before = q.get("failed", 0)
        # 对面回来了
        sinks = Sinks(1)
        try:
            subprocess.run([PY, "-c",
                            "from app.db import get_conn\n"
                            "with get_conn() as c:\n"
                            "    c.execute(\"UPDATE push_jobs SET callback=?\", ('" + sinks.urls[0] + "',))\n"
                            "    c.commit()"], cwd=ROOT, env={**os.environ, "WORKBENCH_WORKSPACE": HOME})
            d = call("POST", "/api/entity/revocations/revive?older_than=0", token=tok_o)
            d2 = call("POST", "/api/entity/revocations/drain?limit=50", token=tok_o)
            time.sleep(0.4)
            q2 = call("GET", "/api/entity/revocations/queue", token=tok_o)["queue"]
            return {"failed_before": failed_before, "revive": d, "drain": d2,
                    "delivered": len(sinks.hits[0]) > 0, "failed_after": q2.get("failed", 0)}
        finally:
            sinks.close()
    finally:
        kill_node(p)


def main():
    migrate()
    out = {"fanout": [], "batch": [], "revive": None}
    # A. 扇出规模（并发 8）
    for n in (1, 10, 50):
        out["fanout"].append(scenario_fanout(n, concurrency=8, batch=16))
        print("fanout", out["fanout"][-1], flush=True)
    # B. 串行对照（并发 1）
    for n in (10, 50):
        out["fanout"].append(dict(scenario_fanout(n, concurrency=1, batch=1), legacy=True))
        print("serial", out["fanout"][-1], flush=True)
    # C. 坏边：8 条订阅里 7 条是死的（各吃满 1.5 s 超时），1 条活的
    out["fanout"].append(scenario_fanout(8, concurrency=1, batch=1, n_dead=7))
    print("dead-serial", out["fanout"][-1], flush=True)
    out["fanout"].append(scenario_fanout(8, concurrency=8, batch=16, n_dead=7))
    print("dead-concurrent", out["fanout"][-1], flush=True)
    # D. 批量
    out["batch"].append(scenario_batch(10, batch=1))
    print("batch-1", out["batch"][-1], flush=True)
    out["batch"].append(scenario_batch(10, batch=16))
    print("batch-16", out["batch"][-1], flush=True)
    # E. 死信
    out["revive"] = scenario_revive()
    print("revive", out["revive"], flush=True)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
