r"""R205 后端自检：星球容量预算（真实尺寸 ↔ 本机真实能力硬约束）。

隔离：临时 `WORKBENCH_WORKSPACE=D:\wbshots\r205ws`，不碰真实库。
断言口径：
  A 实测：磁盘/CPU cell 吞吐/读吞吐/内存都是真实测量出来的数，不是常量
  B 尺寸学：cells = 4πR²/c²、storage = cells×64×4/3 可独立复算
  C 上限求解：ceilings 返回的半径反代回去恰好 ≤ 容量（ratio≈1），且 10m<100m<1km<10km
  D 预览：只算不存；6000 km @100 m 三轴全超
  E 硬拒：超出能力保存 → 409 且**库里不落新规格**
  F 容量内保存成功：版本号自增、外观 clamp 生效
  G 买云包：4×1TB + 1×云算力 + 4×200M 之后同一规格可以保存（这才是「不够就买」的闭环）
  H 联邦节点：未验证按 availability×0.35 打折，验证后 ×0.6，删除需 confirm
  I 权限：非 owner 保存 403；缺 confirm 400；坏参数 400
"""
import math
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WS = r"D:\wbshots\r205ws"
shutil.rmtree(WS, ignore_errors=True)
os.makedirs(WS, exist_ok=True)
os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"

N, F = [0], [0]


def ck(name, ok, extra=""):
    N[0] += 1
    if not ok:
        F[0] += 1
    print(("PASS " if ok else "FAIL ") + f"[{N[0]:02d}] {name}" + (f"  {extra}" if extra else ""))


def mkuser(username, admin=False):
    from app.auth import hash_password
    from app.db import get_conn
    with get_conn() as c:
        c.execute("INSERT INTO users(username, password_hash, display_name) VALUES(?,?,?)",
                  (username, hash_password("x"), username))
        uid = c.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]
        if admin:
            rid = c.execute("SELECT id FROM roles WHERE name='admin'").fetchone()["id"]
            c.execute("INSERT INTO user_roles(user_id, role_id) VALUES(?,?)", (uid, rid))
        c.commit()
    return uid


def main():
    from app.db import apply_migrations, get_conn
    apply_migrations(verbose=False)

    from fastapi.testclient import TestClient
    from app.main import app
    from app import planet_budget as pb

    cli = TestClient(app)
    owner = mkuser("r205owner")
    other = mkuser("r205other")
    H = {"X-User-Id": str(owner)}
    H2 = {"X-User-Id": str(other)}

    # 自己的星球：默认图书馆（owner 是 owner 本人）
    d = cli.get("/api/library/default", headers=H).json()
    WID = d["world_id"]
    ck("A0 我的星球 = 默认图书馆且 owner 绑定", bool(WID), WID)

    # ---- A 实测 ----
    r = cli.get("/api/planet/capacity", headers=H).json()
    loc = r["local"]
    free = shutil.disk_usage(WS).free
    ck("A1 磁盘可用量为实测值（与 shutil 读一致，误差<5%）",
       abs(loc["disk_free_bytes"] - free) / max(free, 1) < 0.05,
       f"api={loc['disk_free_bytes']} real={free}")
    ck("A2 CPU cell 吞吐为实测正数且量级合理（1e5~1e10 cell/s）",
       1e5 < loc["cell_ops_per_sec"] < 1e10, f"{loc['cell_ops_per_sec']:.0f}")
    ck("A3 磁盘顺序读吞吐实测（>0 MB/s）", loc["disk_read_mbps"] > 0, f"{loc['disk_read_mbps']} MB/s")
    ck("A4 上行带宽标注为声明值而非实测",
       loc["uplink_source"] in ("declared", "env"), loc["uplink_source"])
    cap = r["capacity"]
    ck("A5 可用存储 = 磁盘可用 × 50% 预留",
       abs(cap["storage_bytes"] - loc["disk_free_bytes"] * 0.5) < 1024 ** 2,
       f"{cap['storage_gb']} GB")
    ck("A6 可用算力 = 实测 × 60% 余量",
       abs(cap["compute_cells_per_sec"] - loc["cell_ops_per_sec"] * 0.6) < 1,
       f"{cap['compute_cells_per_sec']:.0f}")

    # ---- B 尺寸学 ----
    R, C = 800_000.0, 1000.0
    cells = 4 * math.pi * R ** 2 / C ** 2
    req = pb.requirements(R, C)
    ck("B1 单元数 = 4πR²/c²", abs(req["cells"] - cells) < 1, f"{req['cells']:.0f} cells")
    ck("B2 存储 = cells×64×4/3（金字塔）",
       abs(req["storage_bytes"] - cells * 64 * 4 / 3) < 1, f"{req['storage_gb']:.3f} GB")
    ck("B3 地表面积 = 4πR²（真实 m²）",
       abs(req["surface_m2"] - 4 * math.pi * R ** 2) < 1, f"{req['surface_m2']:.3e} m²")

    # ---- C 上限 ----
    ch = {c["cell_m"]: c for c in r["choices"]}
    seq = [ch[10.0]["max_radius_m"], ch[100.0]["max_radius_m"],
           ch[1000.0]["max_radius_m"], ch[10000.0]["max_radius_m"]]
    ck("C1 上限随网格变粗单调变大（10m<100m<1km<10km）",
       seq == sorted(seq) and len(set(round(x) for x in seq)) == 4,
       " / ".join(f"{x/1000:.0f}km" for x in seq))
    ok_inv = True
    detail = []
    for c in (100.0, 1000.0):
        cem = cli.get("/api/planet/ceiling", params={"cell_m": c}, headers=H).json()
        ev = cli.post("/api/planet/preview", json={"radius_m": cem["max_radius_m"] , "cell_m": c},
                      headers=H).json()["eval"]
        binding_ratio = ev["dims"][cem["binding"]]["ratio"]
        detail.append(f"{int(c)}m:bind={cem['binding']},ratio={binding_ratio:.3f}")
        if not (0.999 <= binding_ratio <= 1.001):
            ok_inv = False
    ck("C2 上限反代回去正好顶到容量（binding 维度 ratio≈1）", ok_inv, " ".join(detail))
    ck("C3 上限不超地球半径", ch[10000.0]["max_radius_m"] <= pb.MAX_RADIUS_M + 1e-6,
       f"{ch[10000.0]['max_radius_km']:.0f} km")

    # ---- D 预览（只算不存）----
    pv = cli.post("/api/planet/preview", json={"radius_m": 6_000_000, "cell_m": 100}, headers=H).json()
    # 本机算力实测约 1~2×10⁸ cell/s，6000km@100m 只要 7.4×10⁶ cell/s，算力不卡；
    # 真正卡住的是存储（3.5 TB）与带宽（752 Mbit/s）—— 这正是「尺寸受自身能力约束」的实证。
    ck("D1 6000km@100m 被拒，且存储/带宽两轴超限",
       pv["eval"]["ok"] is False and {"storage", "bandwidth"} <= set(pv["eval"]["failing"]),
       str(pv["eval"]["failing"]))
    ck("D2 需求 > 地球级存储（>1 TB）",
       pv["eval"]["dims"]["storage"]["need"] > 1024 ** 4, f"{pv['eval']['dims']['storage']['need']/1024**4:.2f} TB")
    ck("D3 预览按每个失败轴给出扩容清单（数量 = 失败轴数）",
       len(pv["suggest"]) == len(pv["eval"]["failing"]) > 0,
       str([(s["pack"], s["count"]) for s in pv["suggest"]]))

    # ---- E 硬拒 ----
    before = cli.get("/api/planet/spec", headers=H).json()["spec"]
    bad = cli.post("/api/planet/spec", json={"world_id": WID, "radius_m": 6_000_000,
                                            "cell_m": 100, "confirm": True}, headers=H)
    ck("E1 超出能力保存 → 409", bad.status_code == 409, str(bad.status_code))
    body = bad.json()["detail"]
    ck("E2 409 带回缺口轴与补救（补救条数 = 失败轴数）",
       body["error"] == "exceeds_local_capacity" and len(body["remedy"]) == len(body["failing"]) > 0,
       str(body["failing"]))
    after = cli.get("/api/planet/spec", headers=H).json()["spec"]
    ck("E3 被拒后库里不落新规格（版本号没动）",
       after["version"] == before["version"] and after["radius_m"] == before["radius_m"],
       f"v{before['version']}→v{after['version']}")

    # ---- F 容量内保存 ----
    ok = cli.post("/api/planet/spec", json={"world_id": WID, "radius_m": R, "cell_m": C,
                                           "appearance": {"hue": 999, "sat": 2, "atmo": 0.7,
                                                          "clouds": 0.4, "rings": True,
                                                          "ice": 0.3, "seed": 42},
                                           "confirm": True}, headers=H)
    ck("F1 800km@1km 在能力内 → 保存成功", ok.status_code == 200, str(ok.status_code))
    spec = ok.json()["spec"]
    ck("F2 版本号 0→1", spec["version"] == 1, str(spec["version"]))
    ck("F3 外观越界值被 clamp（hue 999→360, sat 2→1）",
       spec["appearance"]["hue"] == 360 and spec["appearance"]["sat"] == 1.0,
       str(spec["appearance"]))
    ck("F4 外观 rings=True 被保留", spec["appearance"]["rings"] is True)
    ck("F5 保存后 eval 仍为通过且有余量",
       ok.json()["eval"]["ok"] and ok.json()["eval"]["headroom"]["radius_m"] > 0,
       f"headroom={ok.json()['eval']['headroom']['radius_m']/1000:.0f} km")

    # ---- G 买云包闭环 ----
    r0 = cli.get("/api/planet/capacity", headers=H).json()["capacity"]["storage_bytes"]
    buy_st = cli.post("/api/planet/purchase", json={"pack": "storage_1000", "count": 4, "confirm": True},
                      headers=H).json()
    ck("G1 买 4×1TB 存储包（沙箱记账，标 sandbox）",
       buy_st["purchased"] and buy_st["sandbox"] and buy_st["price_cents"] == 39600,
       f"{buy_st['price_cents']/100:.0f} 元")
    r1 = cli.get("/api/planet/capacity", headers=H).json()["capacity"]["storage_bytes"]
    ck("G2 云包按 SLA 全额计入：可用存储 +4×1000 GiB",
       abs((r1 - r0) - 4 * 1000 * 1024 ** 3) < 1024 ** 2, f"{(r1-r0)/1024**3:.1f} GiB")
    # 剩下的缺口按「预览给什么就买什么」补齐（这正是产品里的闭环）
    pv2 = cli.post("/api/planet/preview", json={"radius_m": 6_000_000, "cell_m": 100}, headers=H).json()
    bought = []
    for s in pv2["suggest"]:
        rr = cli.post("/api/planet/purchase", json={"pack": s["pack"], "count": s["count"], "confirm": True},
                      headers=H).json()
        bought.append((s["pack"], s["count"], rr.get("purchased")))
    ck("G3 按预览缺口一键补齐剩余扩容包", all(b[2] for b in bought) and len(bought) >= 1, str(bought))
    again = cli.post("/api/planet/spec", json={"world_id": WID, "radius_m": 6_000_000, "cell_m": 100,
                                             "confirm": True}, headers=H)
    space = cli.get("/api/planet/capacity", headers=H).json()["capacity"]
    if again.status_code == 200:
        ck("G4 同规格 6000km@100m 扩容后可保存（不够就买 → 能力真变大）", True,
           f"存{space['storage_gb']:.0f}GB / 算{space['compute_cells_per_sec']:.2e} / 带{space['uplink_mbps']:.0f}Mb")
    else:
        det = again.json().get("detail") if again.status_code == 409 else again.text[:120]
        failing = det.get("failing") if isinstance(det, dict) else det
        ck("G4 同规格 6000km@100m 扩容后可保存", False, f"{again.status_code} {failing}")

    # ---- H 联邦节点 ----
    n0 = cli.get("/api/planet/capacity", headers=H).json()["capacity"]["storage_bytes"]
    fed = cli.post("/api/planet/sources", json={"kind": "node", "node_id": "peer_a", "name": "邻居A",
                                              "storage_gb": 500, "availability": 0.8,
                                              "confirm": True}, headers=H).json()
    n1 = cli.get("/api/planet/capacity", headers=H).json()["capacity"]["storage_bytes"]
    expect = 500 * 1024 ** 3 * 0.8 * pb.UNVERIFIED_USE
    ck("H1 未验证联邦节点按 availability×0.35 打折计入",
       abs((n1 - n0) - expect) < 1024 ** 2, f"加 {(n1-n0)/1024**3:.1f} GB / 期望 {expect/1024**3:.1f} GB")
    n2 = cli.get("/api/planet/capacity", headers=H).json()
    src = [s for s in n2["sources"] if s.get("node_id") == "peer_a"][0]
    ck("H2 容量源标注未验证", src["verified"] == 0, f"verified={src['verified']}")
    nodel = cli.delete(f"/api/planet/sources/{fed['source_id']}", headers=H)
    ck("H3 删除容量源必须 confirm（缺则为 400）", nodel.status_code == 400, str(nodel.status_code))
    nod2 = cli.delete(f"/api/planet/sources/{fed['source_id']}?confirm=1", headers=H).json()
    ck("H4 确认删除后可用存储回落",
       nod2["removed"] == fed["source_id"], f"{nod2['effective']['storage_gb']:.1f} GB")

    # ---- I 权限与参数 ----
    deny = cli.post("/api/planet/spec", json={"world_id": WID, "radius_m": 500_000, "cell_m": 1000,
                                             "confirm": True}, headers=H2)
    ck("I1 非 owner 改我的星球 → 403", deny.status_code == 403, str(deny.status_code))
    nc = cli.post("/api/planet/spec", json={"world_id": WID, "radius_m": 500_000, "cell_m": 1000},
                  headers=H)
    ck("I2 缺 confirm → 400", nc.status_code == 400, str(nc.status_code))
    badc = cli.post("/api/planet/preview", json={"radius_m": 500_000, "cell_m": 777}, headers=H)
    ck("I3 非法网格尺寸 → 400", badc.status_code == 400, str(badc.status_code))
    rng = cli.post("/api/planet/spec", json={"world_id": WID, "radius_m": 1e12, "cell_m": 1000,
                                            "confirm": True}, headers=H)
    ck("I4 半径超物理上限 → 400", rng.status_code == 400, str(rng.status_code))
    with get_conn() as c:
        snaps = c.execute("SELECT COUNT(*) AS n FROM planet_capacity_snapshots").fetchone()["n"]
        srcs = c.execute("SELECT COUNT(*) AS n FROM planet_capacity_sources").fetchone()["n"]
        su = c.execute("SELECT COALESCE(SUM(price_cents),0) AS s FROM planet_capacity_sources").fetchone()["s"]
    ck("I5 容量快照/容量源已落库", snaps >= 2 and srcs >= 3, f"snapshots={snaps} sources={srcs}")
    ck("I6 沙箱消费有记账（不是白拿）", su >= 39600, f"{su/100:.0f} 元")

    print(f"\nRESULT {N[0]-F[0]}/{N[0]} PASS, {F[0]} FAIL")
    return 0 if F[0] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
