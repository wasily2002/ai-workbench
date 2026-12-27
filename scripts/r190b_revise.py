"""R190b 探针：给"已有模型"发修订句，看后端 revise 是否真改到几何。

客户会说「再高一点」「换成木头的」「涂成黑色」这类话，前端据此原地换几何。
这里先确认后端对这些句子的行为，避免前端把"没改"当成"改好了"。
"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8013"


def post(path, body, timeout=25):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    base = post("/api/model3d/compose", {"prompt": "做一个 1.2 米的餐桌"})
    m0 = base["model"]
    bb0 = base["bb"]
    print("base: %s bb=%s" % (m0["name"], bb0))
    for text in ["再高一点", "换成木头的", "涂成黑色", "腿细一点", "再宽一点"]:
        j = post("/api/model3d/compose", {"prompt": text, "model": m0})
        if not j.get("ok"):
            print("%-8s FAIL %s" % (text, j))
            return 1
        m1 = j["model"]
        bb1 = j["bb"]
        ch = []
        if abs(bb1["h"] - bb0["h"]) > 1e-6:
            ch.append("h %.2f→%.2f" % (bb0["h"], bb1["h"]))
        if abs(bb1["w"] - bb0["w"]) > 1e-6:
            ch.append("w %.2f→%.2f" % (bb0["w"], bb1["w"]))
        if [q.get("c") for q in m1["parts"]] != [q.get("c") for q in m0["parts"]]:
            ch.append("color")
        if [q.get("m") for q in m1["parts"]] != [q.get("m") for q in m0["parts"]]:
            ch.append("mat")
        if len(m1["parts"]) != len(m0["parts"]):
            ch.append("parts %d→%d" % (len(m0["parts"]), len(m1["parts"])))
        print("%-8s source=%-6s kind=%-6s 变化=%s  reply=%s"
              % (text, j.get("source"), m1.get("kind"), ",".join(ch) or "无", (j.get("reply") or "")[:40]))
        # 把改过的作为新的基线，模拟"连着改"
        m0 = m1
    print("RESULT R190B-PROBE-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
