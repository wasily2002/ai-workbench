"""R178 复验：落款邮箱 / Message-ID / last_in_at 取最大值。"""
import json
import time
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8013"


def call(path, method="GET", body=None):
    data = json.dumps(body or {}).encode() if method != "GET" else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


q = call("/api/crm/deals/1/quote", "POST", {
    "items": [
        {"name": "铝支架 CNC 加工", "spec": "6061-T6 阳极氧化", "qty": 200, "unit_price": 38.5},
        {"name": "工装/夹具摊销", "spec": "一次性", "qty": 1, "unit_price": 1200},
        {"name": "表面处理", "spec": "阳极氧化 黑色", "qty": 200, "unit_price": 4.2},
    ],
    "tax_rate": 13, "valid_days": 15, "lead_days": 20,
    "note": "含税含运费（广东省内），模具费一次性计入首单"})
print("quote:", {k: q.get(k) for k in ("ok", "quote_no", "size", "total", "error")})

from openpyxl import load_workbook
ws = load_workbook(Path(q["file"])).active
for row in ws.iter_rows(min_row=ws.max_row - 3, max_row=ws.max_row, values_only=True):
    cells = [str(c) for c in row if c not in (None, "")]
    if cells:
        print("tail:", " | ".join(cells))

s = call("/api/crm/deals/1/send", "POST", {
    "subject": q["mail"]["subject"], "body": q["mail"]["body"], "attach_quote": True})
print("send:", s)

time.sleep(1)
print("mail sync:", call("/api/mail/12/sync?limit=20", "POST", {}))
print("crm sync:", call("/api/crm/sync", "POST", {}))
d = call("/api/crm/deals/1")
print("deal:", d["deal"]["stage"], d["deal"]["amount"], "last_in=", d["deal"]["last_in_at"],
      "last_out=", d["deal"]["last_out_at"], "| events:", len(d["events"]))
print("最新 3 个事件:", [(e["kind"], e["title"][:34]) for e in d["events"][:3]])
print("board kpi:", call("/api/crm/board")["kpi"])
