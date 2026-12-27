# -*- coding: utf-8 -*-
import os
import sys
import json
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login  # noqa: E402

tok = login()
H = {"Authorization": "Bearer " + tok} if tok else {}


def get(path):
    req = urllib.request.Request(BASE + path, headers=H)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            code, body = r.status, r.read().decode("utf-8")
    except Exception as e:
        print(path, "-> ERR", e)
        return {}
    print(path, "->", code)
    try:
        return json.loads(body)
    except Exception:
        print("   non-json:", body[:200])
        return {}


def post(path, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers=dict(H, **{"Content-Type": "application/json"}))
    with urllib.request.urlopen(req, timeout=180) as r:
        return r.status, r.read().decode("utf-8")


q = urllib.parse.quote("饕餮魑魅魍魉")
d = get("/api/ai/browse?mode=content&limit=30&q=" + q)
print("   total=%s hint=%s" % (d.get("total"), (d.get("hint") or "")[:100]))
print("   suggest=%s can_seed=%s" % (d.get("suggest"), d.get("can_seed")))

d2 = get("/api/ai/browse?mode=content&limit=30&q=")
print("   empty-q: total=%s note=%s mode=%s items=%s"
      % (d2.get("total"), d2.get("note"), d2.get("mode"), len(d2.get("items") or [])))

d3 = get("/api/ai/corpus")
print("   corpus:", d3)

code, body = post("/api/ai/corpus/seed", {"max_files": 5})
print("seed ->", code, body[:200])
