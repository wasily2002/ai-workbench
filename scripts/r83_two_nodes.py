"""R83：两个**真实进程**的跨节点实测（不是模拟钥匙）。

R82 用 `derive_private_key` 造了三把钥匙证明"链能验"，但那是实验室。
这条脚本起第二个 uvicorn（独立工作区、独立 SQLite、独立节点密钥、另一个端口），
让 A 与 B 通过真实 HTTP 交换凭证，验证三件事：

  1. 凭证能从 B 交到 A，A 中继后再验，`distinct_signers == 2`（两个真实节点身份）；
  2. 把 B 的公钥记进 A 的 `node_trust` 表后，`strict=true` 才认；删掉就拒；
  3. B 撤回那条链后，A 拉 B 的公开撤回清单，把旧凭证判死（级联到中继过的副本）。

用法：
  python scripts/r83_two_nodes.py [--n 20]
输出：eval/results/r83-two-nodes.json
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
A = "http://127.0.0.1:8010"
B = "http://127.0.0.1:8011"
B_HOME = r"D:\tmp-wb\nodeB"
OUT = os.path.join(ROOT, "eval", "results", "r83-two-nodes.json")


def call(base, method, path, body=None, token=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def timed(fn, n):
    xs, last = [], None
    for _ in range(n):
        t0 = time.perf_counter()
        last = fn()
        xs.append((time.perf_counter() - t0) * 1000.0)
    xs.sort()
    return {"n": n, "p50_ms": round(statistics.median(xs), 1),
            "p95_ms": round(xs[int(len(xs) * 0.95) - 1], 1),
            "max_ms": round(xs[-1], 1)}, last


def migrate(home):
    os.makedirs(home, exist_ok=True)
    env = {**os.environ, "WORKBENCH_WORKSPACE": home}
    subprocess.run([PY, "-c", "from app.db import apply_migrations; apply_migrations(verbose=False)"],
                   cwd=ROOT, env=env, check=True)


def start_b():
    env = {**os.environ, "WORKBENCH_WORKSPACE": B_HOME, "WORKBENCH_NODE_ID": "nodeB",
           "COGNITION_WEB": "0"}
    log = open(os.path.join(B_HOME, "uv.log"), "wb")
    p = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                          "--port", "8011"], cwd=ROOT, env=env, stdout=log, stderr=log)
    for _ in range(60):
        try:
            if call(B, "GET", "/api/health", timeout=2):
                return p
        except Exception:
            time.sleep(1)
    p.kill()
    raise SystemExit("node B 起不来，看 D:\\tmp-wb\\nodeB\\uv.log")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    a = ap.parse_args()

    migrate(os.path.expanduser("~/.ai-workbench"))     # A 侧补 099
    migrate(B_HOME)
    proc = start_b()
    try:
        # --- B 侧：两个用户（拥有者 / 观察者）+ 一个实体 + 一条链，观察者取凭证 ---
        # 必须用"别人"来观察：拥有者自己看自己会走 owner 分支，凭证里没有 link_id，
        # 后面那套撤回级联就永远测不到（第一次跑就是这么假绿的）。
        tag = int(time.time()) % 100000
        owner_name, viewer_name = f"nodeb-own{tag}", f"nodeb-view{tag}"
        for u in (owner_name, viewer_name):
            call(B, "POST", "/api/auth/register", {"username": u, "password": "nodeb-pass-123"})
        tok_b = call(B, "POST", "/api/auth/login",
                     {"username": owner_name, "password": "nodeb-pass-123"})["token"]
        tok_v = call(B, "POST", "/api/auth/login",
                     {"username": viewer_name, "password": "nodeb-pass-123"})["token"]
        ent = call(B, "POST", "/api/entity", {"name": "B星上的灯塔", "kind": "place",
                                              "world_id": "w_nodeB", "visibility": "link",
                                              "capabilities": ["beam", "weather"],
                                              "state": {"pose": {"x": 0, "y": 0, "z": -12},
                                                        "size": {"w": 1, "h": 3, "d": 1},
                                                        "lamp": "on"}}, tok_b)
        did = ent["did"]
        actor_v = call(B, "GET", "/api/entity/whoami", token=tok_v)["actor"]
        link = call(B, "POST", f"/api/entity/{did}/link",
                    {"to_did": actor_v, "world_id": "w_nodeB"}, tok_b)
        rc = call(B, "POST", f"/api/entity/{did}/observe",
                  {"camera": {"pos": {"x": 0, "y": 1.7, "z": 0}, "yaw": 0, "fov_h": 60},
                   "occluders": [], "ttl": 120}, tok_v)
        assert rc.get("proof") and rc.get("link_id"), rc

        b_did = call(B, "GET", "/api/entity/node-key")["did"]
        b_jwk = call(B, "GET", "/api/entity/node-key")["jwk"]
        a_did = call(A, "GET", "/api/entity/node-key")["did"]
        assert b_did != a_did, "两个进程必须有两把不同的节点密钥"

        # --- A 侧：先验 B 的单张凭证（用 B 的公钥，不是本机公钥）---
        single = call(A, "POST", "/api/entity/verify-receipt", {"receipt": rc})

        # --- A 中继一层，得到两节点链 ---
        tok_a = call(A, "POST", "/api/auth/login",
                     {"username": "r81demo", "password": "r81-demo-pass"})["token"]
        hop = call(A, "POST", "/api/entity/witness", {"receipt": rc, "ttl": 60}, tok_a)
        chain = call(A, "POST", "/api/entity/verify-chain", {"chain": [rc, hop]})

        # --- 严格模式：信任表里没有 B 就拒；加了才认 ---
        strict_before = call(A, "POST", "/api/entity/verify-chain",
                             {"chain": [rc, hop], "strict": True})
        call(A, "POST", "/api/entity/trust",
             {"did": b_did, "jwk": b_jwk, "label": "nodeB（第二个进程）"}, tok_a)
        try:
            strict_after = call(A, "POST", "/api/entity/verify-chain",
                                {"chain": [rc, hop], "strict": True})
        finally:
            call(A, "DELETE", f"/api/entity/trust/{b_did}", token=tok_a)

        # --- 撤回：B 撤链 → A 拉 B 的清单 → 旧凭证（含中继副本）判死 ---
        live_before = call(A, "POST", "/api/entity/verify-live", {"receipt": rc})
        call(B, "POST", f"/api/entity/links/{link['link_id']}/revoke", {}, tok_b)
        revs = call(B, "GET", f"/api/entity/{did}/revocations")["revocations"]
        revoked_ids = [x["link_id"] for x in revs]
        dead = call(A, "POST", "/api/entity/verify-chain",
                    {"chain": [rc, hop], "revoked": revoked_ids})
        print("  [debug] receipt.link_id =", rc.get("link_id"), "revoked_ids =", revoked_ids,
              "=>", dead.get("reason"))

        # --- 时延（跨进程 HTTP，仍是回环）---
        lat = {}
        lat["observe@B"], _ = timed(lambda: call(B, "POST", f"/api/entity/{did}/observe",
                                                 {"camera": {"pos": {"x": 0, "y": 1.7, "z": 0},
                                                             "yaw": 0, "fov_h": 60},
                                                  "occluders": [], "ttl": 120}, tok_b), a.n)
        lat["witness@A"], _ = timed(lambda: call(A, "POST", "/api/entity/witness",
                                                 {"receipt": rc, "ttl": 60}, tok_a), a.n)
        lat["chain2@A"], _ = timed(lambda: call(A, "POST", "/api/entity/verify-chain",
                                                {"chain": [rc, hop]}), a.n)

        out = {"nodes": {"A": {"base": A, "did": a_did}, "B": {"base": B, "did": b_did}},
               "entity": did, "link_id": link["link_id"],
               "single_receipt": {k: single.get(k) for k in ("ok", "reason", "key_source")},
               "chain": {k: chain.get(k) for k in ("ok", "reason", "hops", "distinct_signers", "path")},
               "strict": {"before": strict_before.get("reason"),
                          "after": strict_after.get("reason")},
               "live_before": {"ok": live_before.get("ok"), "reason": live_before.get("reason")},
               "revocations_at_B": len(revoked_ids),
               "after_revoke": {"ok": dead.get("ok"), "reason": dead.get("reason")},
               "latency": lat}
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

        print("A did:", a_did)
        print("B did:", b_did)
        print("单张凭证(A 验 B):", out["single_receipt"])
        print("两节点链:", out["chain"])
        print("严格模式 信任表前/后:", out["strict"])
        print("撤回前 live:", out["live_before"], "| 撤回清单条数:", out["revocations_at_B"])
        print("撤回后链:", out["after_revoke"])
        for k, v in out["latency"].items():
            print(f"  {k:12s} p50 {v['p50_ms']:6.1f} ms  p95 {v['p95_ms']:6.1f} ms")
        print("wrote", OUT)
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
