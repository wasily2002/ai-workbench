r"""R204 后端自检：未成年人支付前置拦截（挂在 pay.create_topup 上的门禁）。

隔离：临时 `WORKBENCH_WORKSPACE=D:\wbshots\r204ws`，不碰真实库。
断言口径：
  A 档位：默认三档（<8 禁付 / 8–16 单笔 50 月 200 / 16–18 单笔 100 月 400），env 可覆盖
  B 未绑定成员：默认放行但记 skipped 审计；strict 模式拒
  C 未成年无监护人同意 → 403 且**不产生订单**
  D 同意后单笔超限 → 403 per_order_limit；合规 → 下单成功且订单带 tier 快照
  E 月度累计封顶 → monthly_limit；退款不回冲额度
  F 不满 8 周岁：即使有同意也拒
  G 16–18 档：100 元过、120 元拒
  H 成年账号不受限
  I 权限：无凭据 401；读别人的守护状态 403（非 admin）
"""
import os
import shutil
import sys
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WS = r"D:\wbshots\r204ws"
shutil.rmtree(WS, ignore_errors=True)
os.makedirs(WS, exist_ok=True)
os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"
os.environ.pop("WB_MINOR_STRICT", None)
os.environ.pop("WB_MINOR_LIMITS", None)

N, F = [0], [0]


def ck(name, ok, extra=""):
    N[0] += 1
    if not ok:
        F[0] += 1
    print(("PASS " if ok else "FAIL ") + f"[{N[0]:02d}] {name}" + (f"  {extra}" if extra else ""))


def mkuser(username, birthdate=None, admin=False, buyer=False):
    from app.auth import hash_password
    from app.db import get_conn
    with get_conn() as c:
        c.execute("INSERT INTO users(username, password_hash, display_name, birthdate)"
                  " VALUES(?,?,?,?)", (username, hash_password("x"), username, birthdate))
        uid = c.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]
        role = "admin" if admin else ("buyer" if buyer else None)
        if role:
            rid = c.execute("SELECT id FROM roles WHERE name=?", (role,)).fetchone()["id"]
            c.execute("INSERT INTO user_roles(user_id, role_id) VALUES(?,?)", (uid, rid))
        if birthdate:
            from app.minor import is_minor
            c.execute("UPDATE users SET is_minor=? WHERE id=?", (1 if is_minor(birthdate) else 0, uid))
        c.commit()
    return uid


def years_ago(n, plus_days=0):
    d = date.today().replace(year=date.today().year - n)
    if plus_days:
        d = d + timedelta(days=plus_days)
    return d.isoformat()


def main():
    from app.db import apply_migrations, get_conn
    apply_migrations(verbose=False)

    from fastapi.testclient import TestClient
    from app.main import app
    cli = TestClient(app)

    ops = mkuser("r204ops", admin=True)
    u12 = mkuser("r204kid12", years_ago(12))
    u16 = mkuser("r204kid16", years_ago(16, plus_days=-30))
    u7 = mkuser("r204kid7", years_ago(7))
    uadult = mkuser("r204adult", years_ago(30))
    viewer = mkuser("r204viewer", buyer=True)
    H = {"X-User-Id": str(ops)}

    def group_member(tag):
        g = cli.post("/api/group/groups", json={"name": f"未成年守护-{tag}"}).json()
        gid = g["group"]["id"]
        mid = cli.get(f"/api/group/groups/{gid}/wallet").json()["member_id"]
        return gid, mid

    # ---- A 档位 ----
    r = cli.get("/api/minor/limits").json()
    tiers = {(t["tier"]): t for t in r["tiers"]}
    ck("A1 默认三档限额",
       tiers.get("0_8", {}).get("per_order_cents") == 0
       and tiers.get("8_16", {}).get("per_order_cents") == 5000
       and tiers.get("8_16", {}).get("monthly_cents") == 20000
       and tiers.get("16_18", {}).get("per_order_cents") == 10000
       and r["source"] == "default", str(r["tiers"])[:90])
    old = os.environ.get("WB_MINOR_LIMITS")
    os.environ["WB_MINOR_LIMITS"] = "6000,24000,12000,48000"
    r2 = cli.get("/api/minor/limits").json()
    t2 = {t["tier"]: t for t in r2["tiers"]}
    ck("A2 env 覆盖生效且标注来源",
       t2["8_16"]["per_order_cents"] == 6000 and t2["16_18"]["monthly_cents"] == 48000
       and "WB_MINOR_LIMITS" in r2["source"], r2["source"])
    if old is None:
        os.environ.pop("WB_MINOR_LIMITS", None)
    else:
        os.environ["WB_MINOR_LIMITS"] = old

    # ---- B 未绑定成员 ----
    gid_b, mid_b = group_member("unbound")
    r = cli.post("/api/pay/topup", json={"group_id": gid_b, "member_id": mid_b, "cents": 900000})
    ck("B1 未绑定成员默认放行并给出结论", r.status_code == 200
       and r.json()["minor"]["reason"] == "unverified_member", str(r.json())[:90])
    with get_conn() as c:
        a = c.execute("SELECT result, reason FROM minor_pay_attempts WHERE member_id=? ORDER BY id DESC",
                      (mid_b,)).fetchone()
    ck("B2 未校验也留审计（skipped）", a and a["result"] == "skipped" and a["reason"] == "unverified_member",
       f"{a['result']}/{a['reason']}" if a else "none")
    os.environ["WB_MINOR_STRICT"] = "1"
    gid_b2, mid_b2 = group_member("strict")
    r = cli.post("/api/pay/topup", json={"group_id": gid_b2, "member_id": mid_b2, "cents": 100})
    ck("B3 严格模式拒绝未绑定成员", r.status_code == 403 and "minor_unverified" in r.text, r.text[:60])
    os.environ.pop("WB_MINOR_STRICT", None)

    # ---- C 未成年无同意 ----
    gid12, mid12 = group_member("kid12")
    cli.post("/api/minor/bind", json={"member_id": mid12, "user_id": u12}, headers=H)
    r = cli.post("/api/pay/topup", json={"group_id": gid12, "member_id": mid12, "cents": 3000})
    ck("C1 未成年未同意 → 403 guardian_consent_required",
       r.status_code == 403 and "guardian_consent_required" in r.text, r.text[:70])
    with get_conn() as c:
        n = c.execute("SELECT COUNT(*) n FROM pay_orders WHERE member_id=?", (mid12,)).fetchone()["n"]
    ck("C2 被拒时不留订单（门禁在生成支付串之前）", n == 0, f"orders={n}")
    st = cli.get("/api/minor/status", params={"user_id": u12}, headers=H).json()
    ck("C3 状态接口给出未成年/档位/未同意",
       st["is_minor"] and st["tier"] == "8_16" and not st["guardian_consent"]
       and st["monthly_cents"] == 20000, f"age={st['age']} tier={st['tier']}")

    # ---- D 同意后限额 ----
    r = cli.post("/api/minor/guardian-consent",
                 json={"guardian_name": "张三", "guardian_id_no": "440300199001011234",
                       "guardian_contact": "13800000000", "user_id": u12}, headers=H)
    ck("D1 监护人同意落库且身份证只存哈希",
       r.status_code == 200 and r.json()["id_stored"] == "sha256", str(r.json())[:80])
    r = cli.post("/api/pay/topup", json={"group_id": gid12, "member_id": mid12, "cents": 6000})
    ck("D2 单笔超 50 元被拒", r.status_code == 403 and "per_order_limit" in r.text, r.text[:60])
    r = cli.post("/api/pay/topup", json={"group_id": gid12, "member_id": mid12, "cents": 5000})
    ok1 = r.status_code == 200
    ck("D3 单笔 50 元放行且订单带档位快照", ok1 and r.json()["minor"]["tier"] == "8_16", str(r.json())[:80])
    no1 = r.json()["order_no"] if ok1 else ""
    with get_conn() as c:
        o = c.execute("SELECT minor_tier, minor_check FROM pay_orders WHERE order_no=?", (no1,)).fetchone()
    ck("D4 订单快照落库（minor_tier/minor_check）",
       o and o["minor_tier"] == "8_16" and o["minor_check"] == "ok", f"{o['minor_tier']}/{o['minor_check']}" if o else "none")

    # ---- E 月度累计（档位是单笔 50/月 200，所以要 4 笔 50 才顶满） ----
    cli.post("/api/pay/mock/pay", json={"order_no": no1})
    nos = []
    for i in range(3):
        r = cli.post("/api/pay/topup", json={"group_id": gid12, "member_id": mid12, "cents": 5000})
        if r.status_code == 200:
            nos.append(r.json()["order_no"])
            cli.post("/api/pay/mock/pay", json={"order_no": nos[-1]})
    ck("E1 未到月度上限前可连续下 4 笔 50 元", len(nos) == 3, f"extra_orders={len(nos)}")
    r = cli.post("/api/pay/topup", json={"group_id": gid12, "member_id": mid12, "cents": 100})
    ck("E2 累计满 200 → monthly_limit", r.status_code == 403 and "monthly_limit" in r.text, r.text[:60])
    usd = cli.get("/api/minor/status", params={"user_id": u12}, headers=H).json()
    ck("E3 本月已用 20000 / 剩余 0", usd["month_used_cents"] == 20000 and usd["month_remaining_cents"] == 0,
       f"used={usd['month_used_cents']}")
    cli.post(f"/api/pay/orders/{nos[-1]}/refund", json={"reason": "测试退款"})
    usd2 = cli.get("/api/minor/status", params={"user_id": u12}, headers=H).json()
    ck("E4 退款不回冲额度（防先充后退刷额度）", usd2["month_used_cents"] == 20000,
       f"used={usd2['month_used_cents']}")

    # ---- F 不满 8 周岁 ----
    gid7, mid7 = group_member("kid7")
    cli.post("/api/minor/bind", json={"member_id": mid7, "user_id": u7}, headers=H)
    cli.post("/api/minor/guardian-consent",
             json={"guardian_name": "李四", "guardian_id_no": "440300199001015678",
                   "guardian_contact": "13900000000", "user_id": u7}, headers=H)
    r = cli.post("/api/pay/topup", json={"group_id": gid7, "member_id": mid7, "cents": 100})
    ck("F1 不满 8 周岁即使有同意也拒", r.status_code == 403 and "minor_under_8" in r.text, r.text[:60])

    # ---- G 16–18 档 ----
    gid16, mid16 = group_member("kid16")
    cli.post("/api/minor/bind", json={"member_id": mid16, "user_id": u16}, headers=H)
    cli.post("/api/minor/guardian-consent",
             json={"guardian_name": "王五", "guardian_id_no": "440300199001019012",
                   "guardian_contact": "13700000000", "user_id": u16}, headers=H)
    r = cli.post("/api/pay/topup", json={"group_id": gid16, "member_id": mid16, "cents": 12000})
    ck("G1 16–18 档单笔 120 元被拒", r.status_code == 403 and "per_order_limit" in r.text, r.text[:60])
    r = cli.post("/api/pay/topup", json={"group_id": gid16, "member_id": mid16, "cents": 10000})
    ck("G2 16–18 档单笔 100 元放行", r.status_code == 200 and r.json()["minor"]["tier"] == "16_18",
       str(r.json())[:70])

    # ---- H 成年 ----
    gid_a, mid_a = group_member("adult")
    cli.post("/api/minor/bind", json={"member_id": mid_a, "user_id": uadult}, headers=H)
    r = cli.post("/api/pay/topup", json={"group_id": gid_a, "member_id": mid_a, "cents": 300000})
    ck("H1 成年账号不受限额约束", r.status_code == 200 and r.json()["minor"]["tier"] == "adult", r.text[:60])

    # ---- I 权限 ----
    r = cli.get("/api/minor/status", params={"user_id": u12})
    ck("I1 无凭据 401", r.status_code == 401, str(r.status_code))
    r = cli.get("/api/minor/status", params={"user_id": u12}, headers={"X-User-Id": str(viewer)})
    ck("I2 非本人且非 admin 读守护状态 403", r.status_code == 403 and "forbidden" in r.text, r.text[:60])
    r = cli.post("/api/minor/birthdate", json={"birthdate": "2030-01-01"}, headers=H)
    ck("I3 未来生日 400", r.status_code == 400 and "birthdate_in_future" in r.text, r.text[:60])

    # ---- J 拦截留痕可查 ----
    at = cli.get("/api/minor/attempts", params={"user_id": u12}, headers=H).json()["items"]
    reasons = {a["reason"] for a in at}
    ck("J1 拦截留痕含 per_order_limit / monthly_limit",
       {"per_order_limit", "monthly_limit"} <= reasons, str(sorted(reasons))[:90])
    ck("J2 留痕带额度快照", any(a["limit_cents"] == 5000 and a["month_used_cents"] is not None for a in at),
       str(at[0]["limit_cents"]) if at else "none")

    print(f"\nRESULT {'PASS' if F[0] == 0 else 'FAIL'} {N[0]-F[0]}/{N[0]}")
    return 0 if F[0] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
