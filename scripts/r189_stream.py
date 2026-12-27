# -*- coding: utf-8 -*-
"""看「一句话建模」这条消息在副驾流里到底吐出哪些事件。"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login  # noqa: E402

TOK = login()
BRIEF = "做一个 600×400×10 的铝板，四角各一个孔"


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + TOK})
    return urllib.request.urlopen(req, timeout=120)


sid = json.loads(call("POST", "/api/ai/sessions", {"title": "R189 建模自检"}).read())["id"]
print("session", sid)

with call("POST", "/api/ai/sessions/%s/stream" % sid, {"text": BRIEF}) as r:
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        ev = json.loads(payload)
        t = ev.get("type")
        if t == "delta":
            continue
        print("EVENT", t, json.dumps({k: v for k, v in ev.items() if k != "type"},
                                     ensure_ascii=False)[:400])
