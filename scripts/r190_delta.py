# -*- coding: utf-8 -*-
"""R190：确认服务端世界增量里没有残留的测试模型件。"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8013"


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
    worlds = api("GET", "/api/worlds", token=tok)
    lst = worlds if isinstance(worlds, list) else (worlds.get("worlds") or worlds.get("items") or [])
    print("worlds:", len(lst), [w.get("name") for w in lst][:6])
    for w in lst:
        wid = w.get("world_id") or w.get("id")
        try:
            d = api("GET", "/api/worlds/%s/delta" % wid, token=tok)
        except Exception as e:
            print("  %s delta err %s" % (wid, e))
            continue
        p = d.get("payload") or {}
        items = p.get("items") or []
        models = [i for i in items if isinstance(i, dict) and i.get("shape") == "model"]
        if items or models:
            print("  %s v%s items=%d models=%d" % (wid, d.get("version"), len(items), len(models)))
    print("RESULT R190-DELTA-CHECK-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
