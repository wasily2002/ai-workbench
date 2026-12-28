# -*- coding: utf-8 -*-
"""R192 后端自检：树 / 一组（布局 + 软硬容差）/ 天空。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import model3d as M
from app import model3d_scene as S


def show(tag, obj):
    print("--", tag)
    print("  ", json.dumps(obj, ensure_ascii=False)[:700])


def main() -> int:
    # 树：阔叶 / 针叶
    for t in ("一棵 6 米高的树", "一棵松树，8 米高", "香樟 4.5 米"):
        m, r = M.compose(t)
        bb = M._bbox(m["parts"])
        mats = sorted({q.get("m") for q in m["parts"]})
        print("[tree] %-14s kind=%s parts=%d bb=%.2f×%.2f×%.2f mats=%s"
              % (t, m["kind"], len(m["parts"]), bb["w"], bb["h"], bb["d"], mats))
        print("        reply:", r)

    # 一组
    for t in ("给我在街边摆个咖啡座，2 桌 4 椅",
              "弄个野餐位",
              "摆个街角小景",
              "给我布置一个办公位"):
        sc = S.scene(t)
        if not sc:
            print("[scene] MISS", t)
            continue
        print("[scene] %s → %s items=%d ok=%s gross=%s issues=%d(%d hard)"
              % (t, sc["name"], len(sc["items"]), sc["ok"], sc["gross"],
                 len(sc["issues"]), len([x for x in sc["issues"] if x["kind"] == "hard"])))
        print("        at:", [(i["label"], i["at"], i["ry"]) for i in sc["items"]])
        for x in sc["issues"][:4]:
            print("        issue:", x["kind"], x["note"])
        for line in sc["think"]:
            print("        think:", line)

    # 硬冲突：把两把椅子摆到同一处，材质是金属（几乎不让）
    big = S.scene("弄个野餐位")
    assert big
    hard = S.check([{"label": "钢架A", "mat": "metal", "w": 0.6, "d": 0.6, "at": {"dx": 0.0, "dz": 0.0}},
                    {"label": "钢架B", "mat": "metal", "w": 0.6, "d": 0.6, "at": {"dx": 0.15, "dz": 0.0}},
                    {"label": "坐垫A", "mat": "fabric", "w": 0.5, "d": 0.5, "at": {"dx": 3.0, "dz": 0.0}},
                    {"label": "靠包B", "mat": "fabric", "w": 0.5, "d": 0.5, "at": {"dx": 3.30, "dz": 0.0}}])
    for x in hard:
        print("[tol]", x["kind"], "overlap=%.3f allowed=%.3f" % (x["overlap"], x["allowed"]), x["note"])

    # 天空
    for t in ("傍晚的天空", "星空", "阴天", "来点雾"):
        sk = S.sky(t)
        print("[sky] %-8s →" % t, sk["name"] if sk else "MISS", sk["env"] if sk else "")

    print("RESULT R192-BE-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
