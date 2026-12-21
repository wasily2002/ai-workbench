"""志愿节点：领一块任务单 → 本机算 → ed25519 签名 → 提交（R22）。

它就是「其他工作台借算力给我」的那一端，只是跑在本机方便验收。真实节点只要做同样四步：

    GET  /api/compute/outsource/board                  # 看任务板
    POST /api/compute/outsource/tasks/{id}/claim       # 领单（node_id + public_key）
    # 本地按 spec 重算（同一份输入 → 同一份字节）
    POST /api/compute/outsource/tasks/{id}/submit      # payload_b64 + digest + sig

用法：
    .venv\\Scripts\\python.exe scripts\\compute_node.py --url http://127.0.0.1:8010 --limit 3
    # 需要鉴权时加 --token <token>
私钥保存在 ~/.ai-workbench/node_key.hex（首次运行自动生成），公钥随提交上报。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import compute_verify as verify  # noqa: E402  只借它的规范化 / 重算 / 签名


def key_path() -> Path:
    base = os.environ.get("AI_WORKBENCH_CACHE") or (Path.home() / ".ai-workbench")
    d = Path(base)
    d.mkdir(parents=True, exist_ok=True)
    return d / "node_key.hex"


def load_or_make_key() -> str:
    p = key_path()
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    k = Ed25519PrivateKey.generate().private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption()).hex()
    p.write_text(k, encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return k


def call(url: str, path: str, body: dict | None = None, token: str = "", timeout: int = 60):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/") + path, data=data,
                                 headers={"Content-Type": "application/json",
                                          **({"X-Workbench-Token": token} if token else {})},
                                 method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"ok": False, "http": e.code, "detail": e.read().decode("utf-8", "ignore")[:300]}


def solve_one(url: str, task: dict, node_id: str, pk: str, token: str = "") -> dict:
    tid = task["task_id"]
    pub = verify.public_key_of(pk)
    claimed = call(url, f"/api/compute/outsource/tasks/{tid}/claim",
                   {"node_id": node_id, "label": "本机志愿节点", "public_key": pub}, token)
    if not claimed.get("ok"):
        return {"task_id": tid, "ok": False, "stage": "claim", "detail": claimed}
    spec = claimed["spec"]
    t0 = time.perf_counter()
    raw = verify.recompute(spec)                    # 本机真算
    ms = round((time.perf_counter() - t0) * 1000, 1)
    dg = verify.sha256_hex(raw)
    sig = verify.sign_payload(pk, claimed["spec_digest"], dg)
    res = call(url, f"/api/compute/outsource/tasks/{tid}/submit",
               {"node_id": node_id, "payload_b64": base64.b64encode(raw).decode("ascii"),
                "digest": dg, "sig": sig, "public_key": pub}, token, timeout=180)
    return {"task_id": tid, "ok": res.get("ok", False), "state": res.get("state"),
            "sampled": res.get("sampled"), "note": res.get("note"),
            "compute_ms": ms, "bytes": len(raw), "credit": res.get("credit")}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8010")
    ap.add_argument("--limit", type=int, default=1)
    ap.add_argument("--node-id", default="local-volunteer")
    ap.add_argument("--token", default=os.environ.get("WORKBENCH_API_TOKEN", ""))
    args = ap.parse_args(argv)

    pk = load_or_make_key()
    board = call(args.url, f"/api/compute/outsource/board?limit={args.limit}", None, args.token)
    if not board.get("tasks"):
        print(json.dumps({"ok": False, "reason": "board_empty", "board": board}, ensure_ascii=False))
        return 1
    out = [solve_one(args.url, t, args.node_id, pk, args.token) for t in board["tasks"]]
    total = sum((o.get("credit") or {}).get("delta", 0) for o in out)
    print(json.dumps({"node_id": args.node_id, "tasks": out, "delta": total,
                      "stats": call(args.url, "/api/compute/outsource/stats", None, args.token)},
                     ensure_ascii=False, indent=2))
    return 0 if all(o.get("ok") for o in out) else 2


if __name__ == "__main__":
    raise SystemExit(main())
