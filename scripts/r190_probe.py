"""R190 探针：世界里的 AI 建模要用的数据形状是否齐。

只验三件事：
1. /api/model3d/compose 对几种典型说法都返回真构件（不是 block 占位）；
2. parts 的 t 都落在前端 spMdlPartGeo 支持的六类里（box/cyl/cone/sph/torus/prism/lathe）；
3. bb 有三个键且是米制量级（落位/取景都靠它）。
"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8013"
OK_T = {"box", "cyl", "cone", "sph", "torus", "prism", "lathe"}
CASES = [
    "做一个 1.2 米的餐桌",
    "做个书架，1.8 米高",
    "做一个带靠背的椅子",
    "做一个 0.6 米的花瓶",
    "做一个台灯",
    "做一个机器人",
    "给我一辆红色的车",
    "亮一点",
]


def post(path, body, timeout=25):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def main():
    fails = []
    for text in CASES:
        st, j = post("/api/model3d/compose", {"prompt": text})
        if st != 200 or not j.get("ok"):
            fails.append("%s → http %s ok=%s" % (text, st, j.get("ok")))
            continue
        model = j.get("model") or {}
        parts = model.get("parts") or []
        bb = j.get("bb") or {}
        ts = sorted({q.get("t") for q in parts})
        bad = [t for t in ts if t not in OK_T]
        dims = (bb.get("w"), bb.get("h"), bb.get("d"))
        print("%-22s kind=%-8s parts=%2d  t=%s  bb=%s reply=%s"
              % (text, model.get("kind"), len(parts), ",".join(ts), dims, (j.get("reply") or "")[:38]))
        if not parts:
            fails.append("%s → 没有构件" % text)
        if bad:
            fails.append("%s → 前端不支持的几何 %s" % (text, bad))
        if len(dims) != 3 or any(d is None for d in dims):
            fails.append("%s → bb 缺键 %s" % (text, dims))
        if parts and max(dims) > 60:
            fails.append("%s → bb 不是米制（%s）" % (text, dims))
    print("")
    if fails:
        print("FAIL %d:" % len(fails))
        for f in fails:
            print("  - " + f)
        return 1
    print("RESULT R190-PROBE-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
