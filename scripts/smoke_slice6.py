"""切片 6 真机冒烟：对运行中的服务打两条链路。

1) 算力 dispatch → report（HTTP，落真库 metadata.db）
2) 两个 WebSocket 客户端同房互见（真进程，不是 TestClient）

用法：.venv\\Scripts\\python.exe scripts\\smoke_slice6.py
"""
import asyncio
import json
import sys

import httpx
import websockets

BASE = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000"


def compute_chain():
    with httpx.Client(base_url=BASE, timeout=30) as c:
        p = c.post("/api/compute/providers", json={
            "name": "smoke-provider", "capability": "smoke-cap",
            "price_per_unit": 0.25, "max_concurrency": 2}).json()
        job = c.post("/api/compute/jobs", json={"job_type": "smoke-cap"}).json()
        d = c.post(f"/api/compute/jobs/{job['id']}/dispatch", json={}).json()
        rep = d["report"]
        r = c.get(f"/api/compute/jobs/{job['id']}/report").json()
        print("  dispatch ok:", d["ok"], "| provider:", p.get("id"), "| job:", job["id"])
        print("  report:", json.dumps({"status": rep["status"], "totals": rep["totals"]}, ensure_ascii=False))
        print("  results:", [x["result_hash"][:12] for x in rep["results"]])
        assert d["ok"] is True, d
        assert r["totals"] == rep["totals"]
        assert rep["totals"]["succeeded"] == 1 and rep["totals"]["amount"] > 0
        return rep


async def ws_chain():
    url = f"{WS}/ws/world/smoke-world"
    async with websockets.connect(url) as a:
        j1 = json.loads(await a.recv())
        async with websockets.connect(url) as b:
            jb = json.loads(await b.recv())
            ja = json.loads(await a.recv())
            await b.send(json.dumps({"x": 1.0, "y": 2.0, "anim": "wave"}))
            relayed = json.loads(await asyncio.wait_for(a.recv(), timeout=5))
            print("  a sees join:", j1, "| b join:", jb, "| a rejoin:", ja)
            print("  a receives from b:", relayed)
            assert j1["clients"] == 1 and jb["clients"] == 2 and ja["clients"] == 2
            assert relayed["type"] == "state" and relayed["x"] == 1.0 and relayed["anim"] == "wave"
    rooms = httpx.get(f"{BASE}/api/ws/rooms", timeout=10).json()
    print("  rooms after close:", rooms)
    assert rooms["rooms"] == []


def main():
    print("[1] 算力 dispatch → report")
    compute_chain()
    print("[2] WebSocket 双客户端互见")
    asyncio.run(ws_chain())
    print("SMOKE PASS")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("SMOKE FAIL:", e)
        sys.exit(1)
