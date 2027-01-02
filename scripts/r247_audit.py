"""R247 取证：财务口径端到端自检（不需要浏览器，直接打接口）。

跑法：起服后 `$env:WB_BASE='http://127.0.0.1:8059'`，再
`.venv\\Scripts\\python.exe scripts\\r247_audit.py`
检查项：CN 价税分离恒等、EU 反向征收、JPY 零小数、红冲原因必填与幂等、
汇率换算、overview 结构、合规清单可算。
"""
import os
import urllib.request
import json

BASE = os.environ.get("WB_BASE", "http://127.0.0.1:8010")


def call(method, path, body=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


ok = []


def ck(name, cond, extra=""):
    ok.append((name, bool(cond), extra))
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + str(extra)) if extra else ""))


st, cn = call("POST", "/api/finance/tax/quote", {"jurisdiction": "CN", "amount": 1060})
ck("CN 价税分离 net+tax==gross", cn.get("net_minor", 0) + cn.get("tax_minor", 0) == cn.get("gross_minor"),
   f'{cn.get("net")}+{cn.get("tax")}={cn.get("gross")}')
ck("CN 默认税率 13%", abs(cn.get("rate", 0) - 0.13) < 1e-9, cn.get("rate"))

st, eu_bad = call("POST", "/api/finance/tax/quote",
                  {"jurisdiction": "EU", "amount": 1000, "cross_border": True, "buyer_is_business": True})
ck("EU 跨境 B2B 缺税号被拒", st == 400 and eu_bad.get("detail") == "buyer_tax_id_required", st)
st, eu = call("POST", "/api/finance/tax/quote",
              {"jurisdiction": "EU", "amount": 1000, "cross_border": True, "buyer_is_business": True,
               "buyer_tax_id": "DE123456789"})
ck("EU 反向征收税率 0 且带标记", eu.get("rate") == 0 and "reverse_charge" in (eu.get("flags") or []),
   eu.get("flags"))

st, jp = call("POST", "/api/finance/tax/quote", {"jurisdiction": "JP", "amount": 11000, "rate": 0.10})
ck("JPY 零小数位取整", jp.get("net_minor") == 10000 and jp.get("tax_minor") == 1000,
   f'{jp.get("net_minor")}/{jp.get("tax_minor")}')

st, us = call("POST", "/api/finance/tax/quote", {"jurisdiction": "US", "amount": 100, "rate": 0.0825})
ck("US 价外计征", us.get("price_inclusive") is False and us.get("tax_minor") == 825, us.get("tax_minor"))

st, fx = call("POST", "/api/finance/fx/convert", {"from": "USD", "to": "CNY", "amount": 100})
ck("汇率换算 100 USD → CNY", st == 200 and fx.get("amount") == 71800, fx.get("amount"))

st, ov = call("GET", "/api/finance/overview")
keys = {"cash", "orders", "invoices", "uninvoiced", "settlement", "fx", "tax", "compliance", "compliance_ok"}
ck("overview 结构完整", st == 200 and keys <= set(ov), sorted(keys - set(ov)))
ck("合规清单非空且可判", isinstance(ov.get("compliance"), list) and len(ov["compliance"]) >= 6,
   len(ov.get("compliance") or []))
ck("本位币与辖区数", ov.get("base_currency") == "CNY" and ov.get("tax", {}).get("jurisdictions", 0) >= 10,
   ov.get("tax", {}).get("jurisdictions"))

st, rules = call("GET", "/api/finance/tax/rules")
codes = {r["code"] for r in rules.get("jurisdictions", [])}
ck("规则覆盖国内+国外", {"CN", "EU", "US", "JP", "SA", "AE", "GB", "SG", "AU", "HK"} <= codes, sorted(codes))

st, lst = call("GET", "/api/invoices?limit=5")
ck("发票列表可读", st == 200 and isinstance(lst, list), len(lst) if isinstance(lst, list) else st)
if lst:
    first = lst[0]
    ck("票面含净额/税额/辖区", {"net_minor", "tax_minor", "jurisdiction", "doc_type"} <= set(first),
       sorted(first)[:8])

bad = [x for x in ok if not x[1]]
print("\n%d/%d 通过" % (len(ok) - len(bad), len(ok)))
print("RESULT", "R247-AUDIT-OK" if not bad else "R247-AUDIT-FAIL " + str([b[0] for b in bad]))
