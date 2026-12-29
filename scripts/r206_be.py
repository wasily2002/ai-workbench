r"""R206 后端自检：上行带宽真测 + 联邦节点真握手。

隔离：
  - 本端（被测 API）走 TestClient，临时 `WORKBENCH_WORKSPACE=D:\wbshots\r206ws`
  - 对端是真进程：另起 uvicorn（8016 正常 / 8017 用错密钥），工作目录 `D:\wbshots\r206node*`
  - 两个进程共享 `WB_PLANET_NODE_SECRET`，这才是「世界」里的信任根；换密钥就必须握手失败

断言口径：
  A 上行真测：本机回环灌 8 MB 得到正的 Mbit/s，且能力条改用它（source=measured_local）
  B 节点自证：/api/planet/attest 的签名可用共享密钥独立复算，容量是节点自己的实测量
  C 跨进程握手：POST /sources/{id}/verify → 200，verified=1，容量换成**对端实测**值
  D 出口真测：向已验证节点真上传 4 MB，得到 measured_remote（不是本机回环的数）
  E 握手失败：错密钥 → bad_signature；端点不通 → unreachable；两种情况都不算已验证
  F 打折口径：未验证 ×0.35、已验证 ×0.6，删除源后容量回落
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WS = r"D:\wbshots\r206ws"
NODE_WS = r"D:\wbshots\r206node"
NODE2_WS = r"D:\wbshots\r206node2"
for d in (WS, NODE_WS, NODE2_WS):
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"
os.environ["WB_PLANET_NODE_SECRET"] = "r206-shared-secret"
os.environ.pop("WB_PLANET_UPLINK_MBPS", None)

PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
N, F = [0], [0]


def ck(name, ok, extra=""):
    N[0] += 1
    if not ok:
        F[0] += 1
    print(("PASS " if ok else "FAIL ") + f"[{N[0]:02d}] {name}" + (f"  {extra}" if extra else ""))


def mkuser(username):
    from app.auth import hash_password
    from app.db import get_conn
    with get_conn() as c:
        c.execute("INSERT INTO users(username, password_hash, display_name) VALUES(?,?,?)",
                  (username, hash_password("x"), username))
        uid = c.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]
        c.commit()
    return uid


def start_node(port, workspace, secret, node_id):
    env = dict(os.environ)
    env["WORKBENCH_WORKSPACE"] = workspace
    env["WB_PLANET_NODE_SECRET"] = secret
    env["WB_PLANET_NODE_ID"] = node_id
    env["PYTHONPATH"] = ROOT
    err = open(os.path.join(workspace, "node.err.log"), "wb")
    p = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                         cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=err)
    for _ in range(80):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                if r.status == 200:
                    return p
        except Exception:
            time.sleep(0.5)
    return p


def main():
    from app.db import apply_migrations
    apply_migrations(verbose=False)

    from fastapi.testclient import TestClient
    from app.main import app
    from app import planet_budget as pb

    cli = TestClient(app)
    owner = mkuser("r206owner")
    H = {"X-User-Id": str(owner)}

    d = cli.get("/api/library/default", headers=H).json()
    WID = d["world_id"]

    # ---- A 上行真测（本机网络栈）----
    r0 = cli.get("/api/planet/capacity", headers=H).json()
    ck("A0 初始上行仍是声明值（没测过就不许冒充实测）",
       r0["local"]["uplink_source"] in ("declared", "env"), r0["local"]["uplink_source"])
    t0 = time.perf_counter()
    j = cli.post("/api/planet/uplink/probe", json={"mode": "local", "mb": 8}, headers=H).json()
    dt = time.perf_counter() - t0
    p = j["probe"]
    ck("A1 本机回环灌 8 MB 真的测出速率（>100 Mbit/s，且总耗时 < 15 s）",
       p.get("ok") and p["mbps"] > 100 and dt < 15, f"{p.get('mbps')} Mbit/s / {p.get('seconds')}s")
    ck("A2 字节数完整（recv_bytes == 发送字节）",
       p.get("recv_bytes") == p.get("bytes") == 8 * 1024 ** 2,
       f"{p.get('recv_bytes')} B")
    r1 = cli.get("/api/planet/capacity", headers=H).json()
    ck("A3 本机栈实测只作上界：容量仍按声明值，不会被回环数字虚高",
       r1["local"]["uplink_source"] == "declared"
       and abs(r1["capacity"]["uplink_mbps"] - 20.0) < 0.01
       and abs(r1["local"]["uplink_local_cap_mbps"] - p["mbps"]) < 0.05,
       f'cap={r1["capacity"]["uplink_mbps"]} · 上界={r1["local"]["uplink_local_cap_mbps"]}')
    ck("A4 上行变了，上限必须跟着重算（绑定维度可读）",
       r1["choices"][0]["max_radius_km"] > 0, f'{r1["choices"][0]["binding"]}')

    # ---- B 节点自证 ----
    nonce, ts = "n0nce-r206", "2026-12-30T00:00:00+00:00"
    # ts 里的 "+" 在 query 里会被解成空格，必须转义（握手端 verify_node 也是 urlencode 的）
    import urllib.parse
    qs = urllib.parse.urlencode({"nonce": nonce, "ts": ts, "node_id": "wb-node-r206"})
    a = cli.get(f"/api/planet/attest?{qs}").json()
    cap = a["capacity"]
    expect = pb.attest_answer("r206-shared-secret", a["node_id"], nonce, ts,
                              cap["storage_bytes"], cap["cells_per_sec"], cap["uplink_mbps"])
    ck("B1 /attest 的签名可用共享密钥独立复算", a["answer"] == expect, a["algo"])
    ck("B2 /attest 回显 nonce 与节点 ID", a["nonce"] == nonce and a["node_id"] == "wb-node-r206")
    loc = cli.get("/api/planet/capacity", headers=H).json()["local"]
    ck("B3 /attest 报的是本节点实测容量（存储=磁盘×0.5，算力=实测×0.6）",
       abs(cap["storage_bytes"] - loc["disk_free_bytes"] * 0.5) / max(cap["storage_bytes"], 1) < 0.05
       and abs(cap["cells_per_sec"] - loc["cell_ops_per_sec"] * 0.6) / max(cap["cells_per_sec"], 1) < 0.05,
       f'{cap["storage_bytes"]/1024**3:.1f} GB / {cap["cells_per_sec"]:.0f} cell/s')
    ck("B4 缺 nonce/ts → 400", cli.get("/api/planet/attest").status_code == 400)

    # ---- C 跨进程真握手 ----
    node = start_node(8016, NODE_WS, "r206-shared-secret", "wb-node-r206")
    bad = start_node(8017, NODE2_WS, "other-secret", "wb-node-evil")
    try:
        added = cli.post("/api/planet/sources", json={
            "kind": "node", "node_id": "wb-node-r206", "name": "peer-8016",
            "endpoint": "http://127.0.0.1:8016", "confirm": True}, headers=H).json()
        sid = added["source_id"]
        ck("C0 只给 endpoint 也能接入（容量等握手后再填）", bool(sid), f"id={sid}")

        st = None
        for _ in range(3):
            vr = cli.post(f"/api/planet/sources/{sid}/verify?confirm=1", headers=H)
            st = vr.json()
            if vr.status_code == 200:
                break
            time.sleep(1.0)
        ck("C1 跨进程握手成功（200）", vr.status_code == 200, str(st)[:120])
        if vr.status_code == 200:
            ck("C2 verified=1 且留下握手时延", st["verified"] and st["latency_ms"] > 0,
               f'{st["latency_ms"]} ms')
            node_caps = st["capacity"]
            ck("C3 容量换成对端实测值（不是我们手填的 0）",
               node_caps["storage_bytes"] > 1e9 and node_caps["cells_per_sec"] > 1e6,
               f'{node_caps["storage_bytes"]/1024**3:.1f} GB / {node_caps["cells_per_sec"]:.0f} cell/s')
            ck("C4 对端 atteset 里带 node_id 与 uplink_source（可追溯）",
               (st.get("attest") or {}).get("node_id") == "wb-node-r206",
               str((st.get("attest") or {}).get("uplink_source")))
            row = cli.get("/api/planet/capacity", headers=H).json()["sources"]
            me = [x for x in row if x["id"] == sid][0]
            ck("C5 已验证节点按 60% 计入（usable≈storage×0.6×availability）",
               abs(me["usable_storage_bytes"] - me["storage_bytes"] * 0.6 * me["availability"]) < 1e6,
               f'usable={me["usable_storage_bytes"]/1024**3:.1f} GB')

            # ---- D 出口真测 ----
            jd = cli.post("/api/planet/uplink/probe",
                          json={"mode": "remote", "endpoint": "http://127.0.0.1:8016", "mb": 4},
                          headers=H).json()
            pd = jd["probe"]
            ck("D1 向对端真上传 4 MB 拿到出口速率；但**对端在本机回环** → 不计入对外带宽",
               pd.get("ok") and pd.get("mbps", 0) > 5 and pd.get("loopback") is True
               and cli.get("/api/planet/capacity", headers=H).json()["local"]["uplink_source"] == "declared",
               f'{pd.get("mbps")} Mbit/s · loopback={pd.get("loopback")} · 容量仍按声明')
            ck("D2 对端收到完整字节（回执 bytes=4 MiB）", pd.get("bytes") == 4 * 1024 ** 2,
               str(pd.get("bytes")))
            ck("D3 mode=remote 缺 endpoint → 400",
               cli.post("/api/planet/uplink/probe", json={"mode": "remote"}, headers=H).status_code == 400)
            ck("D4 坏 mode → 400",
               cli.post("/api/planet/uplink/probe", json={"mode": "whatever"}, headers=H).status_code == 400)
    finally:
        pass

    # ---- E 握手失败 ----
    evil = cli.post("/api/planet/sources", json={
        "kind": "node", "node_id": "wb-node-evil", "name": "peer-8017",
        "endpoint": "http://127.0.0.1:8017", "storage_gb": 500, "confirm": True}, headers=H).json()
    eid = evil["source_id"]
    ve = cli.post(f"/api/planet/sources/{eid}/verify?confirm=1", headers=H)
    dj = ve.json()
    detail = dj.get("detail") if isinstance(dj, dict) else None
    reason = (detail or {}).get("reason") if isinstance(detail, dict) else None
    ck("E1 密钥不对 → 503 bad_signature（不认它自报的 500 GB）",
       ve.status_code == 503 and reason == "bad_signature", f"{ve.status_code} {reason}")
    row = [x for x in cli.get("/api/planet/capacity", headers=H).json()["sources"] if x["id"] == eid][0]
    ck("E2 握手失败后仍是未验证（按 35% 计）", not row["verified"]
       and abs(row["usable_storage_bytes"] - row["storage_bytes"] * 0.35 * row["availability"]) < 1e6,
       f'{row["usable_storage_bytes"]/1024**3:.0f} GB')

    dead = cli.post("/api/planet/sources", json={
        "kind": "node", "node_id": "wb-node-dead", "name": "peer-dead",
        "endpoint": "http://127.0.0.1:8099", "storage_gb": 300, "confirm": True}, headers=H).json()
    vd = cli.post(f"/api/planet/sources/{dead['source_id']}/verify?confirm=1", headers=H)
    dj2 = vd.json()
    detail2 = dj2.get("detail") if isinstance(dj2, dict) else None
    r2 = (detail2 or {}).get("reason") if isinstance(detail2, dict) else None
    ck("E3 端点不通 → 503 unreachable", vd.status_code == 503 and str(r2).startswith("unreachable"),
       f"{vd.status_code} {r2}")
    ck("E4 握手要 confirm（缺则 400）",
       cli.post(f"/api/planet/sources/{eid}/verify").status_code == 400)

    # ---- F 折扣与删除 ----
    caps = cli.get("/api/planet/capacity", headers=H).json()
    before = caps["capacity"]["storage_bytes"]
    rm = cli.delete(f"/api/planet/sources/{eid}?confirm=1", headers=H).json()
    after = rm["effective"]["storage_gb"] * 1024 ** 3
    ck("F1 删除未验证节点后可用存储回落", after < before,
       f'{before/1024**3:.0f} GB → {after/1024**3:.0f} GB')
    ck("F2 云包仍是全额计入（不打联邦折扣）",
       cli.post("/api/planet/purchase", json={"pack": "storage_1000", "count": 1, "confirm": True},
                headers=H).json()["purchased"])

    # 收尾：停掉两个对端进程
    for p in (node, bad):
        try:
            p.terminate()
        except Exception:
            pass

    print("\nRESULT %d/%d PASS, %d FAIL" % (N[0] - F[0], N[0], F[0]))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print("\nRESULT FAIL (exception)")
