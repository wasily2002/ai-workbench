# -*- coding: utf-8 -*-
"""R179 HTTP 侧取证：内核状态 / 真实路由（含模型）/ 一轮迭代。"""
import json
import os
import time
import urllib.request

BASE = os.getenv("WB_BASE") or "http://127.0.0.1:8013"


def call(method, path, body=None, timeout=300):
    data = None
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
        return json.loads(raw), int((time.time() - t0) * 1000)


def main():
    st, _ = call("GET", "/api/ai/kernel/status")
    print("status.active_version", st.get("active_version"), "cases", st.get("cases"))
    print("roles", {k: v["resolved"] for k, v in st["roles"].items()})

    qs = [
        "还有哪些代码没提交",
        "仓库干净吗",
        "工作台里现在堆了多少东西",
        "帮我把上周那个报价单找出来",
        "这台机器今天表现怎么样啊哈哈",
    ]
    out = []
    for q in qs:
        r, ms = call("POST", "/api/ai/kernel/route", {"q": q, "debug": True})
        calls = [c["tool"] for c in r.get("calls") or []]
        print(f"[{q}] -> {calls} src={r.get('source')} conf={r.get('conf')} "
              f"model={r.get('model')} clarify={r.get('clarify')} {ms}ms")
        out.append({"q": q, "calls": calls, "source": r.get("source"),
                    "conf": r.get("conf"), "model": r.get("model"),
                    "clarify": r.get("clarify"), "ctx": r.get("ctx"), "ms": ms})
    with open(r"D:\wbshots\r179_http.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
