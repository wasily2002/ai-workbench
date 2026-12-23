"""R82：端到端时延实测——「见到就存在」的可交互预算。

论文 E6 的验收判据是「拿到签名凭证后 200 ms 内可交互」。这条判据必须用真实
HTTP 往返测，不能用心算函数耗时糊过去。本脚本打 4 条路径：

  observe       带相机观察（数据准入 + 几何门 + 签名 + 落账）
  verify        单凭证离线验签
  witness       中继签一层（A→B）
  chain2/chain3 2 跳 / 3 跳链验签

用法：
  python scripts/r82_latency.py [--user r81demo] [--pass r81-demo-pass]
输出：eval/results/r82-latency.json
"""
import argparse
import json
import os
import statistics
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("WB_BASE", "http://127.0.0.1:8010")
OUT = os.path.join(ROOT, "eval", "results", "r82-latency.json")
TARGET = "did:wb:e:a3bc4f0d14fd5686b7ca2991"      # R81 造的「眼前那台」
CAM = {"pos": {"x": 0, "y": 1.7, "z": 0}, "yaw": 0.0, "fov_h": 60.0}


def call(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())


def timed(fn, n):
    xs = []
    last = None
    for _ in range(n):
        t0 = time.perf_counter()
        last = fn()
        xs.append((time.perf_counter() - t0) * 1000.0)
    xs.sort()
    return {"n": n, "p50_ms": round(statistics.median(xs), 1),
            "p95_ms": round(xs[int(len(xs) * 0.95) - 1], 1),
            "max_ms": round(xs[-1], 1), "last": last}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="r81demo")
    ap.add_argument("--pass", dest="pwd", default="r81-demo-pass")
    ap.add_argument("--n", type=int, default=30)
    a = ap.parse_args()

    tok = call("POST", "/api/auth/login", {"username": a.user, "password": a.pwd})["token"]

    def observe():
        return call("POST", f"/api/entity/{TARGET}/observe",
                    {"camera": CAM, "ttl": 60}, tok)

    rec = observe()
    if not rec.get("proof"):
        print("观察没有拿到凭证：", json.dumps(rec, ensure_ascii=False)[:300])
        sys.exit(1)

    res = {}
    res["observe"] = timed(observe, a.n)
    res["verify"] = timed(lambda: call("POST", "/api/entity/verify-receipt",
                                       {"receipt": rec}), a.n)
    hop = call("POST", "/api/entity/witness", {"receipt": rec, "ttl": 60}, tok)
    res["witness"] = timed(lambda: call("POST", "/api/entity/witness",
                                        {"receipt": rec, "ttl": 60}, tok), a.n)
    res["chain2"] = timed(lambda: call("POST", "/api/entity/verify-chain",
                                       {"chain": [rec, hop]}), a.n)
    hop2 = call("POST", "/api/entity/witness", {"receipt": hop, "ttl": 60}, tok)
    res["chain3"] = timed(lambda: call("POST", "/api/entity/verify-chain",
                                       {"chain": [rec, hop, hop2]}), a.n)

    # 判据：拿到签名后 200 ms 内可交互 = 验签这一跳要远低于 200 ms
    budget = 200.0
    verdict = {k: (v["p95_ms"] <= budget) for k, v in res.items()}
    out = {"base": BASE, "target": TARGET, "n": a.n, "budget_ms": budget,
           "paths": {k: {kk: vv for kk, vv in v.items() if kk != "last"} for k, v in res.items()},
           "verdict": verdict,
           "chain2_reason": (res["chain2"]["last"] or {}).get("reason"),
           "chain3_reason": (res["chain3"]["last"] or {}).get("reason"),
           "chain3_signers": (res["chain3"]["last"] or {}).get("distinct_signers")}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    for k, v in out["paths"].items():
        print(f"  {k:9s} p50 {v['p50_ms']:7.1f} ms  p95 {v['p95_ms']:7.1f} ms  "
              f"max {v['max_ms']:7.1f} ms  {'✓' if verdict[k] else '✗'}")
    print("chain3:", out["chain3_reason"], "signers", out["chain3_signers"])
    print("wrote", OUT)


if __name__ == "__main__":
    main()
