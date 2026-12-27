# -*- coding: utf-8 -*-
"""R175 加工方式接口体检：材料×工艺是否算得出真实量级的参数。"""
import json, urllib.request

B = "http://127.0.0.1:8013"

def get(p):
    with urllib.request.urlopen(B + p, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))

def post(p, body):
    req = urllib.request.Request(B + p, data=json.dumps(body).encode("utf-8"),
                                headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

cat = get("/api/machining/catalog")
print("mats", len(cat["mats"]), "procs", len(cat["procs"]))
print("proc names:", [p["name"] for p in cat["procs"]])

for mat, prompt, L, W, T in [
    ("wood_pine", "铣平面、开一条槽、钻四个孔、刻字", 600, 400, 20),
    ("alu6061", "铣外形轮廓、钻孔", 300, 200, 10),
    ("ss304", "铣平面、钻孔", 200, 120, 8),
    ("marble", "铣外形轮廓", 400, 400, 20),
]:
    p = post("/api/machining/plan", {"mat": mat, "L": L, "W": W, "T": T, "prompt": prompt})
    print("\n==", p["mat_name"], f"{L}x{W}x{T}", "steps", len(p["steps"]), "total", p["total_min"], "min")
    for s in p["steps"]:
        k = {x: s.get(x) for x in ("label", "tool", "dia", "n", "vf", "ap", "ae", "mrr_cm3", "feed_mm_min", "time_min", "ra", "tol")}
        print("  ", {a: b for a, b in k.items() if b is not None})

# 不成立的组合必须拒绝并给替代
print("\ncheck ss304+handsaw:", get("/api/machining/check?mat=ss304&proc=handsaw"))
print("check wood_pine+cnc_face:", get("/api/machining/check?mat=wood_pine&proc=cnc_face")["ok"])

# 刀路
for proc in ("cnc_face", "cnc_slot", "cnc_drill", "bandsaw", "cnc_carve", "sanding", "bend"):
    d = post("/api/machining/path", {"mat": "wood_pine", "proc": proc, "L": 600, "W": 400,
                                     "T": 20, "dia": 12, "ap": 1.5, "ae": 8.4, "depth": 20})
    print("path", proc, "ok" if d.get("ok") else d.get("error"),
          len(d.get("points") or []), "pts", "layers", d.get("layers"))
