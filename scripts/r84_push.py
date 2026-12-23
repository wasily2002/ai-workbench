"""R84：撤回事件**推送**实测（两个真实进程）。

R83 的撤回是"被验证方主动来查"：从撤链到对方下次来查之间，旧凭证在对方手里照样能用。
R84 把这条路径改成推：撤链方在账本落事件后，把签名事件推给订阅者；订阅方落本地缓存，
此后验凭证不必回源。

这条脚本验证四件事：
  1. B（撤链方）登记 A 的回调后，撤链时事件**真的送到了** A（`pushed[].ok == true`）；
  2. A 本地 `foreign_revocations` 有这条事件，且 `verify-live` 直接判 `revoked`——**没有拉 B 的清单**；
  3. 把订阅删掉再撤第二条链：A 此时仍判"有效"（这就是 R83 的窗口期），
     再用 `since_seq` 增量拉一次即可补齐（推送与拉取两条路都要能通）；
  4. 推送的端到端时延（撤链请求返回 → A 本地可见）。

用法：python scripts/r84_push.py
输出：eval/results/r84-push.json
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
B_HOME = r"D:\tmp-wb\nodeB"
OUT = os.path.join(ROOT, "eval", "results", "r84-push.json")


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


def start_b():
    env = {**os.environ, "WORKBENCH_WORKSPACE": B_HOME, "WORKBENCH_NODE_ID": "nodeB",
           "COGNITION_WEB": "0"}
    log = open(os.path.join(B_HOME, "uv84.log"), "wb")
    p = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                          "--port", "8011"], cwd=ROOT, env=env, stdout=log, stderr=log)
    for _ in range(60):
        try:
            if call(B, "GET", "/api/health", timeout=2):
                return p
        except Exception:
            time.sleep(1)
    p.kill()
    raise SystemExit("node B 起不来，看 D:\\tmp-wb\\nodeB\\uv84.log")


def make_link(tok_owner, tok_view, name, tag):
    ent = call(B, "POST", "/api/entity", {"name": f"{name}-{tag}", "kind": "place",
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
               "occluders": [], "ttl": 300}, tok_view)
    assert rc.get("proof") and rc.get("link_id"), rc
    return did, link, rc


def foreign_at_a(from_did, link_id):
    rows = call(A, "GET", f"/api/entity/foreign-revocations?from_did={from_did}",
                token=TOK_A)["revocations"]
    return [r for r in rows if int(r["link_id"]) == int(link_id)]


def main():
    global TOK_A
    migrate(os.path.expanduser("~/.ai-workbench"))
    migrate(B_HOME)
    tok_a = call(A, "POST", "/api/auth/login",
                 {"username": "r81demo", "password": "r81-demo-pass"})["token"]
    TOK_A = tok_a
    proc = start_b()
    try:
        tag = int(time.time()) % 100000
        owner_name, viewer_name = f"nodeb-own{tag}", f"nodeb-view{tag}"
        for u in (owner_name, viewer_name):
            call(B, "POST", "/api/auth/register", {"username": u, "password": "nodeb-pass-123"})
        tok_owner = call(B, "POST", "/api/auth/login",
                         {"username": owner_name, "password": "nodeb-pass-123"})["token"]
        tok_view = call(B, "POST", "/api/auth/login",
                        {"username": viewer_name, "password": "nodeb-pass-123"})["token"]

        a_did = call(A, "GET", "/api/entity/node-key")["did"]
        b_did = call(B, "GET", "/api/entity/node-key")["did"]

        did1, link1, rc1 = make_link(tok_owner, tok_view, "B星灯塔", tag)
        # A 是"持有凭证的一方"，它把自己的回调登记在 B 上（谁撤回，谁负责推）
        sub = call(B, "POST", "/api/entity/revocations/subscribe",
                   {"node_did": a_did,
                    "callback": A + "/api/entity/revocations/ingest"}, tok_owner)

        before = call(A, "POST", "/api/entity/verify-live", {"receipt": rc1})
        t0 = time.perf_counter()
        rev = call(B, "POST", f"/api/entity/links/{link1['link_id']}/revoke", {}, tok_owner)
        push_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        got = foreign_at_a(did1, link1["link_id"])
        after = call(A, "POST", "/api/entity/verify-live", {"receipt": rc1})

        # --- 拉取回退：删掉订阅再撤一条，A 处于"窗口期"，用 since_seq 增量补齐 ---
        subs = call(B, "GET", "/api/entity/revocations/subscriptions", token=tok_owner)
        for s in subs["subscriptions"]:
            call(B, "DELETE", f"/api/entity/revocations/subscriptions/{s['id']}", token=tok_owner)
        did2, link2, rc2 = make_link(tok_owner, tok_view, "B星灯塔二", tag)
        rev2 = call(B, "POST", f"/api/entity/links/{link2['link_id']}/revoke", {}, tok_owner)
        stale = call(A, "POST", "/api/entity/verify-live", {"receipt": rc2})
        full = call(B, "GET", f"/api/entity/{did2}/revocations")["revocations"]
        since = max([int(x.get("ledger_seq") or 0) for x in full] + [0]) - 1
        inc = call(B, "GET", f"/api/entity/{did2}/revocations?since_seq={since}")["revocations"]
        healed = call(A, "POST", "/api/entity/verify-chain",
                      {"chain": [rc2], "revoked": [x["link_id"] for x in inc]})

        out = {
            "nodes": {"A": {"base": A, "did": a_did}, "B": {"base": B, "did": b_did}},
            "push": {
                "subscribe": sub,
                "revoke_pushed": rev.get("pushed"),
                "push_roundtrip_ms": push_ms,
                "foreign_rows_at_A": len(got),
                "foreign_row": got[0] if got else None,
                "live_before": {"ok": before.get("ok"), "reason": before.get("reason")},
                "live_after_push": {"ok": after.get("ok"), "reason": after.get("reason")},
            },
            "pull_fallback": {
                "live_without_push": {"ok": stale.get("ok"), "reason": stale.get("reason")},
                "incremental_count": len(inc),
                "after_pull": {"ok": healed.get("ok"), "reason": healed.get("reason")},
            },
        }
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

        print("A did:", a_did, "| B did:", b_did)
        print("推送:", out["push"]["revoke_pushed"], f"{push_ms} ms")
        print("A 本地收到对端撤回:", out["push"]["foreign_rows_at_A"],
              out["push"]["foreign_row"])
        print("推送前 live:", out["push"]["live_before"], "→ 推送后:", out["push"]["live_after_push"])
        print("窗口期（无推送）live:", out["pull_fallback"]["live_without_push"],
              "| 增量拉", out["pull_fallback"]["incremental_count"], "条 →",
              out["pull_fallback"]["after_pull"])
        print("wrote", OUT)
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
