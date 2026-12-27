"""R178 商业闭环实测：客户 → 商机 → 报价单(xlsx) → 真发邮件 → 收回 → 来信挂上商机。

用真实 163 邮箱当客户（发给自己），所以这条链路是真 SMTP/IMAP，不是 mock。
"""
import json
import sys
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


print("== 1. 建客户")
c = call("/api/crm/clients", "POST", {
    "name": "李工", "company": "惠州精工五金（自测）", "email": "a-zheng314@163.com",
    "phone": "13800000000", "source": "询盘邮件", "note": "R178 闭环自测用，数据可删"})
print(c)
cid = c.get("id")
if not cid:
    cid = call("/api/crm/clients")["items"][0]["id"]
    print("use existing client", cid)

print("== 2. 建商机")
d = call("/api/crm/deals", "POST", {
    "client_id": cid, "title": "VMC850 铝支架 200 件", "amount": 0, "qty": 200,
    "spec": "6061-T6 阳极氧化，公差 ±0.05", "next_follow_at": "2026-12-27",
    "note": "客户要求 20 天交期，含税含运"})
print(d)
did = d.get("id")
if not did:
    did = call("/api/crm/board")["columns"][0]["items"][0]["id"]

print("== 3. 生成报价单")
q = call(f"/api/crm/deals/{did}/quote", "POST", {
    "items": [
        {"name": "铝支架 CNC 加工", "spec": "6061-T6 阳极氧化", "qty": 200, "unit_price": 38.5},
        {"name": "工装/夹具摊销", "spec": "一次性", "qty": 1, "unit_price": 1200},
        {"name": "表面处理", "spec": "阳极氧化 黑色", "qty": 200, "unit_price": 4.2},
    ],
    "tax_rate": 13, "valid_days": 15, "lead_days": 20,
    "note": "含税含运费（广东省内），模具费一次性计入首单"})
print({k: q.get(k) for k in ("ok", "quote_no", "filename", "size", "subtotal", "tax", "total", "error")})
if not q.get("ok"):
    sys.exit(1)
path = Path(q["file"])
print("xlsx 存在:", path.exists(), path)

print("== 4. 读回报价单核对数字")
try:
    from openpyxl import load_workbook
    wb = load_workbook(path)
    ws = wb.active
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 22), values_only=True):
        cells = [str(c) for c in row if c not in (None, "")]
        if cells:
            print("  ", " | ".join(cells)[:110])
except Exception as e:
    print("  读回失败", e)

print("== 5. 真发邮件（带 xlsx 附件）")
s = call(f"/api/crm/deals/{did}/send", "POST", {
    "subject": q["mail"]["subject"], "body": q["mail"]["body"], "attach_quote": True})
print(s)
if not s.get("ok"):
    sys.exit(1)

print("== 6. 收信（IMAP）把刚发的那封拉回来")
print(call("/api/mail/12/sync?limit=20", "POST", {}))
time.sleep(1)

print("== 7. 来信自动挂商机")
print(call("/api/crm/sync", "POST", {}))

print("== 8. 商机详情")
dd = call(f"/api/crm/deals/{did}")
print("stage:", dd["deal"]["stage"], "| amount:", dd["deal"]["amount"],
      "| quote_no:", dd["deal"]["quote_no"], "| last_in:", dd["deal"]["last_in_at"],
      "| last_out:", dd["deal"]["last_out_at"])
print("events:")
for e in dd["events"][:8]:
    print("   ", e["kind"], "|", e["title"], "|", (e["body"] or "")[:60])
print("mails:", [(m["id"], m["subject"][:40], m["has_att"]) for m in dd["mails"][:5]])

print("== 9. 看板")
b = call("/api/crm/board")
print("kpi:", b["kpi"], "| clients:", b["clients"], "| deals:", b["deals"])
for col in b["columns"]:
    print("   ", col["label"], col["count"], col["amount"])

print("== 10. 待跟进")
print(call("/api/crm/followups?days=0")["items"][:3])
print("DEAL_ID", did, "CLIENT_ID", cid)
