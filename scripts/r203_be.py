r"""R203 后端自检：分账对账差异自动建单 + 人工处理台。

隔离：临时 `WORKBENCH_WORKSPACE=D:\wbshots\r203ws`，不碰真实库。
断言口径：
  A 分账提交：内部合计正确；没有通道总额时只记 pending，不判差异、不建单
  B 有通道总额：平账 → matched 无单；差异 → diff + 自动建单（优先级按幅度）
  C 幂等：重复对账复用同一张工单，不刷单
  D 分档：≥100 high / ≥1000 urgent
  E 处置：四动作之一 resolve → 记录结案 + 工单关闭 + 事件留痕；重复处置被拒；平账记录不可处置
  F repost：打回分账为 pending + 批次转 reposted；对开 2FA 的账号要求 step-up
  G 列表与统计：带工单字段与 SLA；stats 口径一致
  H 权限：无凭据 401、无 finance:settle 403
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WS = r"D:\wbshots\r203ws"
shutil.rmtree(WS, ignore_errors=True)
os.makedirs(WS, exist_ok=True)
os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"

N, F = [0], [0]


def ck(name, ok, extra=""):
    N[0] += 1
    if not ok:
        F[0] += 1
    print(("PASS " if ok else "FAIL ") + f"[{N[0]:02d}] {name}" + (f"  {extra}" if extra else ""))


def seed_users():
    from app.auth import hash_password
    from app.db import get_conn
    with get_conn() as c:
        c.execute("INSERT INTO users(username, password_hash, display_name) VALUES(?,?,?)",
                  ("r203ops", hash_password("x"), "对账运维"))
        uid = c.execute("SELECT id FROM users WHERE username='r203ops'").fetchone()["id"]
        admin = c.execute("SELECT id FROM roles WHERE name='admin'").fetchone()["id"]
        c.execute("INSERT INTO user_roles(user_id, role_id) VALUES(?,?)", (uid, admin))
        c.execute("INSERT INTO users(username, password_hash, display_name) VALUES(?,?,?)",
                  ("r203viewer", hash_password("x"), "只看不处置"))
        vid = c.execute("SELECT id FROM users WHERE username='r203viewer'").fetchone()["id"]
        buyer = c.execute("SELECT id FROM roles WHERE name='buyer'").fetchone()["id"]
        c.execute("INSERT INTO user_roles(user_id, role_id) VALUES(?,?)", (vid, buyer))
        c.commit()
    return uid, vid


def make_batch(amounts=(80.0, 20.0)):
    """造一笔已支付订单 + 两条分账，提交成批次。返回 (order_id, batch_id, internal_total)。"""
    from app import settlement
    from app.db import get_conn
    with get_conn() as c:
        cur = c.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status)"
                        " VALUES('effect','demo','b','s',?,'paid')", (sum(amounts),))
        oid = cur.lastrowid
        for acc, amt, role in (("seller", amounts[0], "seller"), ("platform", amounts[1], "platform")):
            c.execute("INSERT INTO revenue_splits(order_id, account, amount, role) VALUES(?,?,?,?)",
                      (oid, acc, amt, role))
        c.commit()
    resp = settlement.submit_split_for_order(oid)
    return oid, resp["batch_id"], resp["internal_total"]


def ticket_count():
    from app.db import get_conn
    with get_conn() as c:
        return c.execute("SELECT COUNT(*) n FROM tickets WHERE source='reconcile'").fetchone()["n"]


def main():
    from app.db import apply_migrations, get_conn
    apply_migrations(verbose=False)
    uid, vid = seed_users()
    H = {"X-User-Id": str(uid)}

    from app import settlement
    from fastapi.testclient import TestClient
    from app.main import app
    cli = TestClient(app)

    # ---- A 提交 ----
    oid, batch1, total1 = make_batch()
    ck("A1 分账提交且内部合计正确", batch1.startswith("mock-batch-") and abs(total1 - 100.0) < 0.001,
       f"{batch1} total={total1}")
    before = ticket_count()
    r = cli.post(f"/api/finance/settlement/batches/{batch1}/reconcile", json={}, headers=H).json()
    ck("A2 没有通道总额只记 pending", r.get("status") == "pending" and r.get("ticket_id") is None, str(r)[:80])
    ck("A3 pending 不建单", ticket_count() == before)

    # ---- B 平账 / 差异 ----
    r = cli.post("/api/finance/settlement/statement", json={"batch_id": batch1, "provider_total": 100.0},
                 headers=H).json()
    ck("B1 通道=内部 → matched 且无工单",
       r.get("status") == "matched" and abs(r.get("diff", 9)) < 0.001 and r.get("ticket_id") is None, str(r)[:80])

    oid2, batch2, _ = make_batch()
    r = cli.post("/api/finance/settlement/statement", json={"batch_id": batch2, "provider_total": 98.5},
                 headers=H).json()
    ck("B2 差 1.5 → diff 且自动建单",
       r.get("status") == "diff" and abs(r["diff"] + 1.5) < 0.001 and r.get("ticket_created") is True,
       f"diff={r.get('diff')} ticket={r.get('ticket_id')}")
    t1 = r.get("ticket_id")
    ck("B3 小额差异优先级 normal", r.get("priority") == "normal", str(r.get("priority")))

    with get_conn() as c:
        t = c.execute("SELECT source, ref_type, ref_id, subject, priority, sla_due_at, resolution_due_at"
                      " FROM tickets WHERE id=?", (t1,)).fetchone()
        ev = c.execute("SELECT COUNT(*) n FROM ticket_events WHERE ticket_id=? AND event='reconcile_diff'",
                       (t1,)).fetchone()["n"]
    ck("B4 工单来源/反查字段正确且带 SLA",
       t["source"] == "reconcile" and t["ref_type"] == "settlement_recon" and t["ref_id"] == r["recon_id"]
       and t["sla_due_at"] and t["resolution_due_at"], f"{t['subject']} {t['priority']}")
    ck("B5 工单事件记了 reconcile_diff", ev == 1)

    # ---- C 幂等 ----
    n_before = ticket_count()
    r2 = cli.post("/api/finance/settlement/statement", json={"batch_id": batch2, "provider_total": 98.5},
                  headers=H).json()
    ck("C1 重复对账复用同一张工单（不刷单）",
       r2.get("ticket_id") == t1 and ticket_count() == n_before, f"ticket={r2.get('ticket_id')}")

    # ---- D 分档 ----
    oid3, batch3, _ = make_batch((700.0, 300.0))
    r3 = cli.post("/api/finance/settlement/statement", json={"batch_id": batch3, "provider_total": 800.0},
                  headers=H).json()
    ck("D1 差 200 → high", r3.get("priority") == "high" and abs(r3["diff"] + 200.0) < 0.001,
       f"diff={r3.get('diff')} prio={r3.get('priority')}")

    _, batch4, _ = make_batch((800.0, 200.0))
    r4 = cli.post("/api/finance/settlement/statement", json={"batch_id": batch4, "provider_total": -500.0},
                  headers=H).json()
    ck("D2 差 1500 → urgent（负数也按绝对值分档）",
       r4.get("priority") == "urgent" and abs(r4["diff"] + 1500.0) < 0.001,
       f"diff={r4.get('diff')} prio={r4.get('priority')}")

    # ---- E 处置 ----
    res = cli.post(f"/api/finance/settlement/recons/{r['recon_id']}/resolve",
                   json={"resolution": "accept_provider", "note": "通道少记 1.5，按通道对账"}, headers=H).json()
    ck("E1 处置成功并结案", res.get("ok") and res.get("status") == "resolved"
       and res.get("resolution") == "accept_provider", str(res)[:90])
    with get_conn() as c:
        row = c.execute("SELECT status, operator_id, resolution_note, resolved_at FROM settlement_reconciliations"
                        " WHERE id=?", (r["recon_id"],)).fetchone()
    ck("E2 记录留痕：状态/操作人/备注/时间都有",
       row["status"] == "resolved" and row["operator_id"] == uid and row["resolution_note"]
       and row["resolved_at"], f"{row['resolution_note'][:16]}")
    with get_conn() as c:
        t = c.execute("SELECT status, closed_at FROM tickets WHERE id=?", (t1,)).fetchone()
        ev = c.execute("SELECT detail FROM ticket_events WHERE ticket_id=? AND event='recon_resolved'",
                       (t1,)).fetchone()
    ck("E3 关联工单被关闭并记 recon_resolved", t["status"] == "closed" and t["closed_at"] and ev,
       (ev["detail"][:40] if ev else "no event"))

    dup = cli.post(f"/api/finance/settlement/recons/{r['recon_id']}/resolve",
                   json={"resolution": "ignore"}, headers=H)
    ck("E4 重复处置被拒（409）", dup.status_code == 409 and "already_resolved" in dup.text)

    with get_conn() as c:
        matched_id = c.execute("SELECT id FROM settlement_reconciliations WHERE status='matched' LIMIT 1").fetchone()["id"]
    non = cli.post(f"/api/finance/settlement/recons/{matched_id}/resolve",
                   json={"resolution": "ignore"}, headers=H)
    ck("E5 平账记录不可处置（409）", non.status_code == 409 and "not_actionable" in non.text)

    bad = cli.post(f"/api/finance/settlement/recons/{r3['recon_id']}/resolve",
                   json={"resolution": "whatever"}, headers=H)
    ck("E6 非法处置动作被拒（409）", bad.status_code == 409 and "bad_resolution" in bad.text)

    # ---- F repost ----
    res = cli.post(f"/api/finance/settlement/recons/{r3['recon_id']}/resolve",
                   json={"resolution": "repost", "note": "金额录错，重推"}, headers=H).json()
    ck("F1 repost 打回分账", res.get("ok") and res.get("resplits_reset", 0) >= 2, f"reset={res.get('resplits_reset')}")
    with get_conn() as c:
        st = [x["settlement_status"] for x in c.execute(
            "SELECT settlement_status FROM revenue_splits WHERE order_id=?", (oid3,)).fetchall()]
        bst = c.execute("SELECT status FROM settlement_batches WHERE batch_id=?", (batch3,)).fetchone()["status"]
    ck("F2 分账回到 pending 且批次转 reposted",
       st and all(s == "pending" for s in st) and bst == "reposted", f"{st} batch={bst}")

    # 开 2FA 的账号：repost 必须带 step-up
    import pyotp
    from app.db import get_conn as _gc
    secret = pyotp.random_base32()
    with _gc() as c:
        c.execute("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE id=?", (secret, uid))
        c.commit()
    no_code = cli.post(f"/api/finance/settlement/recons/{r4['recon_id']}/resolve",
                       json={"resolution": "repost"}, headers=H)
    ck("F3 开 2FA 后 repost 需要二次验证", no_code.status_code == 401 and "step_up_required" in no_code.text,
       no_code.text[:60])
    with_code = cli.post(f"/api/finance/settlement/recons/{r4['recon_id']}/resolve",
                         json={"resolution": "repost", "totp": pyotp.TOTP(secret).now()}, headers=H)
    ck("F4 带正确验证码即可处置", with_code.status_code == 200 and with_code.json().get("ok") is True,
       with_code.text[:60])
    # 关掉 2FA，避免影响后续断言与其他脚本
    with _gc() as c:
        c.execute("UPDATE users SET totp_secret=NULL, totp_enabled=0 WHERE id=?", (uid,))
        c.commit()

    # ---- G 列表与统计 ----
    lst = cli.get("/api/finance/settlement/recons?status=diff", headers=H).json()
    items = lst.get("items") or []
    ck("G1 差异列表带工单状态与订单号",
       bool(items) and all("ticket_status" in it and "order_id" in it for it in items),
       f"n={len(items)}")
    st = cli.get("/api/finance/settlement/stats", headers=H).json()
    ck("G2 stats 口径一致（容差 0.01 / 计数非负）",
       abs(st.get("tolerance", 0) - 0.01) < 1e-9 and st.get("diff_count", -1) >= 0
       and st.get("resolved_count", -1) >= 2, str(st)[:110])

    # ---- H 权限 ----
    anon = cli.get("/api/finance/settlement/stats")
    ck("H1 无凭据 401", anon.status_code == 401, str(anon.status_code))
    forb = cli.get("/api/finance/settlement/stats", headers={"X-User-Id": str(vid)})
    ck("H2 没有 finance:settle 的账号 403", forb.status_code == 403 and "finance:settle" in forb.text,
       forb.text[:50])

    print(f"\nRESULT {N[0]-F[0]}/{N[0]} PASS, {F[0]} FAIL")
    return 0 if F[0] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
