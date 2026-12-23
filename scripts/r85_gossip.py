"""R85：撤回事件的**多跳**传播实测（三个真实进程）。

R84 只走一跳：订阅者收到就完了。R85 让收到的一方继续转发，于是
  B 撤链 → 推到 A → A 落本地并转发 → C 收到，
而 **C 从未联系过 B**：C 只认识 A。这就是 gossip 的最小可验证形态。

同时还验两件事：
  - 撤链接口不再被订阅者拖慢（只入队，队列由后台线程投递）；
  - 重复事件不会无限扩散（已存在的事件 `forwarded = 0`）。

用法：python scripts/r85_gossip.py
输出：eval/results/r85-gossip.json
"""
import json
import os
import subprocess
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
A = "http://127.0.0.1:8010"
B = "http://127.0.0.1:8011"
C = "http://127.0.0.1:8012"
HOMES = {B: r"D:\tmp-wb\nodeB", C: r"D:\tmp-wb\nodeC"}
OUT = os.path.join(ROOT, "eval", "results", "r85-gossip.json")


def call(base, method, path, body=None, token=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def migrate(home):
    os.makedirs(home, exist_ok=True)
    env = {**os.environ, "WORKBENCH_WORKSPACE": home}
    subprocess.run([PY, "-c", "from app.db import apply_migrations; apply_migrations(verbose=False)"],
                   cwd=ROOT, env=env, check=True)


def start(base, name):
    home = HOMES[base]
    port = base.rsplit(":", 1)[1]
    env = {**os.environ, "WORKBENCH_WORKSPACE": home, "WORKBENCH_NODE_ID": name,
           "COGNITION_WEB": "0", "REVPUSH_INTERVAL": "0.5"}
    log = open(os.path.join(home, "uv85.log"), "wb")
    p = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                          "--port", port], cwd=ROOT, env=env, stdout=log, stderr=log)
    for _ in range(60):
        try:
            if call(base, "GET", "/api/health", timeout=2):
                return p
        except Exception:
            time.sleep(1)
    p.kill()
    raise SystemExit(f"{name} 起不来，看 {home}\\uv85.log")


def wait_foreign(base, token, from_did, link_id, t0, timeout=20.0):
    """轮询本地收到的对端撤回（模拟"等事件到达"）；时延以撤链时刻为零点。"""
    while time.perf_counter() - t0 < timeout:
        rows = call(base, "GET", f"/api/entity/foreign-revocations?from_did={from_did}",
                    token=token)["revocations"]
        hit = [r for r in rows if int(r["link_id"]) == int(link_id)]
        if hit:
            return hit[0], (time.perf_counter() - t0) * 1000.0
        time.sleep(0.2)
    return None, (time.perf_counter() - t0) * 1000.0


def main():
    migrate(os.path.expanduser("~/.ai-workbench"))
    migrate(HOMES[B])
    migrate(HOMES[C])
    procs = [start(B, "nodeB"), start(C, "nodeC")]
    try:
        tok_a = call(A, "POST", "/api/auth/login",
                     {"username": "r81demo", "password": "r81-demo-pass"})["token"]

        # --- B：拥有者 + 观察者，观察者拿到一份 B 签名的凭证 ---
        tag = int(time.time()) % 100000
        owner_name, viewer_name = f"nodeb-own{tag}", f"nodeb-view{tag}"
        for u in (owner_name, viewer_name):
            call(B, "POST", "/api/auth/register", {"username": u, "password": "nodeb-pass-123"})
        tok_owner = call(B, "POST", "/api/auth/login",
                         {"username": owner_name, "password": "nodeb-pass-123"})["token"]
        tok_view = call(B, "POST", "/api/auth/login",
                        {"username": viewer_name, "password": "nodeb-pass-123"})["token"]
        ent = call(B, "POST", "/api/entity", {"name": f"B星灯塔{tag}", "kind": "place",
                                             "world_id": "w_nodeB", "visibility": "link",
                                             "capabilities": ["beam"],
                                             "state": {"pose": {"x": 0, "y": 0, "z": -12},
                                                       "size": {"w": 1, "h": 3, "d": 1}}}, tok_owner)
        did = ent["did"]
        actor_v = call(B, "GET", "/api/entity/whoami", token=tok_view)["actor"]
        link = call(B, "POST", f"/api/entity/{did}/link",
                    {"to_did": actor_v, "world_id": "w_nodeB"}, tok_owner)
        rc = call(B, "POST", f"/api/entity/{did}/observe",
                  {"camera": {"pos": {"x": 0, "y": 1.7, "z": 0}, "yaw": 0, "fov_h": 60},
                   "occluders": [], "ttl": 600}, tok_view)

        # --- C：注册一个账号，只为拿 token 读自己的库；C 从不联系 B ---
        c_user = f"nodec-user{tag}"
        call(C, "POST", "/api/auth/register", {"username": c_user, "password": "nodec-pass-123"})
        tok_c = call(C, "POST", "/api/auth/login",
                     {"username": c_user, "password": "nodec-pass-123"})["token"]

        a_did = call(A, "GET", "/api/entity/node-key")["did"]
        b_did = call(B, "GET", "/api/entity/node-key")["did"]
        c_did = call(C, "GET", "/api/entity/node-key")["did"]

        # 订阅链：B → A，A → C。C 只认识 A。
        call(B, "POST", "/api/entity/revocations/subscribe",
             {"node_did": a_did, "callback": A + "/api/entity/revocations/ingest"}, tok_owner)
        call(A, "POST", "/api/entity/revocations/subscribe",
             {"node_did": c_did, "callback": C + "/api/entity/revocations/ingest"}, tok_a)

        live_before = call(C, "POST", "/api/entity/verify-live", {"receipt": rc})

        # --- B 撤链：只入队，立刻返回 ---
        t0 = time.perf_counter()
        rev = call(B, "POST", f"/api/entity/links/{link['link_id']}/revoke", {}, tok_owner)
        revoke_ms = (time.perf_counter() - t0) * 1000.0

        # --- 等事件穿过 A 到 C ---
        row_at_a, ms_a = wait_foreign(A, tok_a, did, link["link_id"], t0)
        row_at_c, ms_c = wait_foreign(C, tok_c, did, link["link_id"], t0)
        live_after = call(C, "POST", "/api/entity/verify-live", {"receipt": rc})

        # --- 重复事件不再扩散（单元测试里覆盖；这里只记录队列状态）---
        q_a = call(A, "GET", "/api/entity/revocations/queue", token=tok_a)["queue"]
        q_c = call(C, "GET", "/api/entity/revocations/queue", token=tok_c)["queue"]

        out = {
            "nodes": {"A": {"base": A, "did": a_did}, "B": {"base": B, "did": b_did},
                      "C": {"base": C, "did": c_did}},
            "chain": "B 撤链 → A 收并转发 → C 收到（C 从未联系 B）",
            "revoke_ms": round(revoke_ms, 1),
            "revoke_response": {k: rev.get(k) for k in ("status", "queued", "seq")},
            "at_A": {"arrived": bool(row_at_a), "ms": round(ms_a, 1),
                     "source": (row_at_a or {}).get("source")},
            "at_C": {"arrived": bool(row_at_c), "ms": round(ms_c, 1),
                     "source": (row_at_c or {}).get("source")},
            "live_before_at_C": {"ok": live_before.get("ok"), "reason": live_before.get("reason")},
            "live_after_at_C": {"ok": live_after.get("ok"), "reason": live_after.get("reason"),
                                "link": live_after.get("link")},
            "queue_A": q_a, "queue_C": q_c,
        }
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

        print("A:", a_did, "| B:", b_did, "| C:", c_did)
        print(f"撤链返回 {revoke_ms:.1f} ms，入队 {rev.get('queued')} 条")
        print(f"A 收到: {bool(row_at_a)} @ {ms_a:.0f} ms  source={out['at_A']['source']}")
        print(f"C 收到: {bool(row_at_c)} @ {ms_c:.0f} ms  source={out['at_C']['source']}")
        print("C 验活：撤前", out["live_before_at_C"], "→ 撤后", out["live_after_at_C"])
        print("wrote", OUT)
    finally:
        for p in procs:
            p.kill()


if __name__ == "__main__":
    main()
