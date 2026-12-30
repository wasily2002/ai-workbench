r"""R207 后端自检：联邦节点「真租借」——写进去、读回来、哈希一致。

R206 的握手只能证明「对端活着、自报有这么些容量」；它到底肯不肯真把空间借出来，没验证过。
这一轮把这条边界做成真事：往对端写 N 片随机数据 → 逐片 GET 读回比对 sha256 → 删掉；
通过才算租借成功，折扣从 45%（只握手）升到 60%（握手+租借），并且可用存储被
「对端自己报的磁盘剩余」封顶。

隔离：
  - 被测端走 TestClient，临时 `WORKBENCH_WORKSPACE=D:\wbshots\r207ws`
  - 对端是真进程 uvicorn:8026，工作区 `D:\wbshots\r207node`（它的 planet_shards 就在那）
  - 两进程共享 `WB_PLANET_NODE_SECRET=r207-shared-secret`
"""
import os
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WS = r"D:\wbshots\r207ws"
NODE_WS = r"D:\wbshots\r207node"
for d in (WS, NODE_WS):
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"
os.environ["WB_PLANET_NODE_SECRET"] = "r207-shared-secret"
os.environ.pop("WB_PLANET_UPLINK_MBPS", None)

PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
PORT = 8026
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


def start_node(port, workspace, node_id):
    env = dict(os.environ)
    env["WORKBENCH_WORKSPACE"] = workspace
    env["WB_PLANET_NODE_SECRET"] = "r207-shared-secret"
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


def shard_files():
    d = os.path.join(NODE_WS, "planet_shards")
    if not os.path.isdir(d):
        return 0
    return len([x for x in os.listdir(d) if not x.endswith(".part")])


def main():
    from app.db import apply_migrations
    apply_migrations(verbose=False)

    from fastapi.testclient import TestClient
    from app.main import app
    from app import planet_budget as pb

    cli = TestClient(app)
    owner = mkuser("r207owner")
    H = {"X-User-Id": str(owner)}
    WID = cli.get("/api/library/default", headers=H).json()["world_id"]

    node = start_node(PORT, NODE_WS, "wb-node-r207")
    try:
        # ---- A 三档折扣：只握手 vs 真租借 ----
        added = cli.post("/api/planet/sources", json={
            "kind": "node", "node_id": "wb-node-r207", "name": "peer-8026",
            "endpoint": f"http://127.0.0.1:{PORT}", "confirm": True}, headers=H).json()
        sid = added["source_id"]
        vr = cli.post(f"/api/planet/sources/{sid}/verify?confirm=1", headers=H)
        ck("A1 跨进程握手成功", vr.status_code == 200, str(vr.json())[:100])
        base = cli.get("/api/planet/capacity", headers=H).json()
        row = [x for x in base["sources"] if x["id"] == sid][0]
        ck("A2 只握手不租借 → 按 45% 计（不是 60%）",
           abs(row["usable_storage_bytes"] - row["storage_bytes"] * 0.45 * row["availability"]) < 1e6,
           f'usable={row["usable_storage_bytes"]/1024**3:.2f} GB · k=0.45')
        ck("A3 租借前 lease_ok=0", not row.get("lease_ok"))
        st_before = base["capacity"]["storage_bytes"]

        # ---- B 真租借：写进去 / 读回来 ----
        lr = cli.post(f"/api/planet/sources/{sid}/lease-check?confirm=1&mb=8", headers=H)
        L = lr.json().get("lease") or {}
        ck("B1 租借校验 200", lr.status_code == 200, str(lr.json())[:140])
        ck("B2 真写满 8 MiB（对端回执字节数==发送字节）",
           L.get("bytes") == 8 * 1024 ** 2 and L.get("read_bytes") == 8 * 1024 ** 2,
           f'{L.get("bytes")} / {L.get("read_bytes")}')
        ck("B3 分成 4 片写，逐片读回 sha256 全一致", L.get("shards") == 4 and L.get("ok"),
           f'shards={L.get("shards")} reason={L.get("reason")}')
        ck("B4 拿到真实写入/读回吞吐（都是正数）",
           (L.get("up_mbps") or 0) > 1 and (L.get("down_mbps") or 0) > 1,
           f'上行 {L.get("up_mbps")} Mb / 下行 {L.get("down_mbps")} Mb')
        ck("B5 对端报了自己的真实磁盘剩余（用于给容量封顶）",
           (L.get("free_bytes") or 0) > 1024 ** 3, f'{L.get("free_bytes", 0)/1024**3:.1f} GB')
        ck("B6 租借完把垃圾删干净：4 片全删，节点目录无残留",
           L.get("deleted") == 4 and shard_files() == 0,
           f'deleted={L.get("deleted")} 目录文件={shard_files()}')

        # ---- C 租借通过后的口径 ----
        eff = (lr.json() or {}).get("effective") or {}
        if not eff:
            ck("C0 租借未通过，后续口径断言跳过", False, str(lr.json())[:120])
            return
        caps = eff
        after = cli.get("/api/planet/capacity", headers=H).json()
        row2 = [x for x in after["sources"] if x["id"] == sid][0]
        ck("C1 lease_ok=1 且记录上行/下行/租借字节",
           row2.get("lease_ok") and row2.get("leased_bytes") == 8 * 1024 ** 2
           and row2.get("lease_up_mbps", 0) > 1,
           f'leased={row2.get("leased_bytes", 0)/1024**2:.0f} MiB')
        ck("C2 折扣升到 60%（握手+真租借）",
           abs(row2["usable_storage_bytes"] - row2["storage_bytes"] * 0.6 * row2["availability"]) < 1e6,
           f'usable={row2["usable_storage_bytes"]/1024**3:.2f} GB')
        ck("C3 可用存储被对端真实剩余空间封顶（storage ≤ lease_free）",
           row2["storage_bytes"] <= row2["lease_free_bytes"] + 1)
        ck("C4 总容量比只握手时更多", caps["storage_gb"] * 1024 ** 3 > st_before,
           f'{st_before/1024**3:.1f} GB → {caps["storage_gb"]:.1f} GB')

        # ---- D 失败路径都要挡住 ----
        import hashlib
        import urllib.parse
        body = os.urandom(64 * 1024)
        sha = hashlib.sha256(body).hexdigest()
        req = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/api/planet/shard/badsig-01", data=body, method="PUT",
            headers={"x-planet-sig": "0" * 64})
        try:
            urllib.request.urlopen(req, timeout=10)
            code = 200
        except urllib.error.HTTPError as e:
            code = e.code
        ck("D1 签名不对的写入被拒（403）", code == 403, str(code))
        ck("D2 每次租借用新 run 前缀（不复用旧分片名）",
           str(L.get("run") or "") and len(str(L.get("run"))) == 12, str(L.get("run")))
        g = cli.get(f"/api/planet/shard/no-such-{int(time.time())}", headers=H)
        ck("D3 读不存在的分片 → 404", g.status_code == 404, str(g.status_code))
        dl = cli.delete(f"/api/planet/shard/{L.get('run')}-00", headers=H)
        ck("D4 删除分片同样要签名（403）", dl.status_code == 403, str(dl.status_code))

        un = cli.post("/api/planet/sources", json={
            "kind": "node", "node_id": "wb-node-raw", "name": "raw",
            "endpoint": f"http://127.0.0.1:{PORT}", "storage_gb": 50, "confirm": True}, headers=H).json()
        raw = cli.post(f"/api/planet/sources/{un['source_id']}/lease-check?confirm=1", headers=H)
        ck("D5 没握手就租借 → 409 not_verified", raw.status_code == 409, str(raw.status_code))
        ck("D6 租借要 confirm（缺则 400）",
           cli.post(f"/api/planet/sources/{sid}/lease-check").status_code == 400)
        ck("D7 两种来源都清掉了：租借后目录仍为 0 个文件", shard_files() == 0, str(shard_files()))
    finally:
        try:
            node.terminate()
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
