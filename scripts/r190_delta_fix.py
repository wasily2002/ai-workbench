# -*- coding: utf-8 -*-
"""R190：看清服务端残留那件模型是什么，并清掉 items 里的 model（保留其它字段不动）。"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8013"
WID = "w_lib_t_6f7b1dea"
DRY = "--apply" not in sys.argv


def api(method, path, body=None, token=""):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    tok = api("POST", "/api/auth/login", {"username": "r89demo", "password": "r89-demo-pass"})["token"]
    d = api("GET", "/api/worlds/%s/delta" % WID, token=tok)
    p = d.get("payload") or {}
    items = p.get("items") or []
    print("version", d.get("version"), "sig_ok", d.get("sig_ok"))
    for it in items:
        print("  item:", json.dumps({k: it.get(k) for k in ("shape", "name", "size", "x", "z", "from", "w", "h", "d")}, ensure_ascii=False))
    if DRY:
        print("dry-run（加 --apply 才写回）")
        return 0
    keep = [it for it in items if not (isinstance(it, dict) and it.get("shape") == "model")]
    if len(keep) == len(items):
        print("没有 model，无需改")
        return 0
    p["items"] = keep
    p.pop("sig", None)
    p.pop("hash", None)
    body = {"payload": p, "version": d.get("version") | 0}
    r = api("POST", "/api/worlds/%s/delta" % WID, body, token=tok)
    print("push ->", json.dumps(r, ensure_ascii=False)[:300])
    d2 = api("GET", "/api/worlds/%s/delta" % WID, token=tok)
    items2 = (d2.get("payload") or {}).get("items") or []
    models = [i for i in items2 if isinstance(i, dict) and i.get("shape") == "model"]
    print("after: version", d2.get("version"), "items", len(items2), "models", len(models))
    return 0 if not models else 1


if __name__ == "__main__":
    sys.exit(main())
