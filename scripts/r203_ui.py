# -*- coding: utf-8 -*-
r"""R203 界面取证：财务页的对账处理台——概览、录入通道总额、差异行、处置面板、处置后回执。

跑在**临时库**服务上（8014，`D:\wbshots\r203uiws`），不碰真实库。
用法：先把 8014 起在临时库上，再跑本脚本。
    $env:WORKBENCH_WORKSPACE='D:\wbshots\r203uiws'; $env:ALLOW_X_USER_ID='true'
    .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8014
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

WS = r"D:\wbshots\r203uiws"
BASE = "http://127.0.0.1:8014"
USER, PWD = "r203demo", "r203-demo-pass"
OUT, ok_all = [], True

os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def seed():
    """造三批：一批平账、一批已有小差异（1.5，normal）、一批待对账（留给我在界面上录总额）。"""
    from app import settlement
    from app.db import apply_migrations, get_conn
    apply_migrations(verbose=False)
    with get_conn() as c:
        if c.execute("SELECT COUNT(*) FROM settlement_batches").fetchone()[0]:
            return
    batches = []
    for amounts, provider in (((80.0, 20.0), 100.0), ((70.0, 30.0), 98.5), ((700.0, 300.0), None)):
        with get_conn() as c:
            cur = c.execute("INSERT INTO orders(order_type, ref_id, buyer, seller, amount, status)"
                            " VALUES('effect','demo','博世','致远时代',?,'paid')", (sum(amounts),))
            oid = cur.lastrowid
            for acc, amt, role in (("seller", amounts[0], "seller"), ("platform", amounts[1], "platform")):
                c.execute("INSERT INTO revenue_splits(order_id, account, amount, role) VALUES(?,?,?,?)",
                          (oid, acc, amt, role))
            c.commit()
        batch = settlement.submit_split_for_order(oid)["batch_id"]
        # 第三批不给通道总额：对账一次 → 落一条 pending 记录（界面上的「未录」行就来自它）
        settlement.reconcile_batch(batch, provider_total=provider)
        batches.append(batch)
    # 让界面上的「待处置」徽标有数：上面那批小差异已经建单了
    return batches


def grant_admin(username):
    """临时库里把演示账号绑到 admin，才能过 finance:settle 的 RBAC。"""
    from app.db import get_conn
    with get_conn() as c:
        uid = c.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
        if not uid:
            return None
        admin = c.execute("SELECT id FROM roles WHERE name='admin'").fetchone()["id"]
        c.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES(?,?)", (uid["id"], admin))
        c.commit()
        return uid["id"]


def main():
    from wb_shot import wb_session

    seed()
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    grant_admin(USER)
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    with wb_session(width=1440, height=1000) as s:
        pg = s.page
        pg.goto(BASE + "/static/app.html", wait_until="domcontentloaded")
        pg.evaluate("t => localStorage.setItem('wb_token', t)", token)
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_timeout(2400)
        pg.click('#nav a[data-view="finance"]')
        pg.wait_for_timeout(1800)

        txt = pg.inner_text("body")
        say("对账概览" in txt and "待处置" in txt, "财务页出现对账概览 KPI")
        say("容差" in txt and "0.01" in txt, "概览写明容差 ±0.01")
        rows = pg.locator("table tbody tr").count()
        say(rows >= 2, "对账记录表有数据", f"rows={rows}")
        say("有差异" in txt or "差异" in txt, "列表里能看到差异记录")
        s.shot("r203-a-recon-board")

        # 在界面上给「还没录通道总额」那一批录总额（内部 1000，通道 800 → 差 200，high）
        pending_row = pg.locator('tr:has-text("未录")').first
        target = pending_row.locator("td").nth(1).inner_text().strip() if pending_row.count() else ""
        say(bool(target), "列表里有一批「未录通道总额」", target)
        pg.fill("#fn-batch", target)
        pg.fill("#fn-total", "800")
        pg.click("#fn-run")
        toast = ""
        for _ in range(40):
            pg.wait_for_timeout(400)
            t = pg.inner_text("body")
            if "建单" in t and "#" in t:
                toast = "建单"
                break
        say(toast == "建单", "录入通道总额后提示已建差异单", target)
        pg.wait_for_timeout(2000)

        # 处置：点第一行（差异/待处置）的「处置」→ 面板 → 填备注 → 以通道账为准
        btn = pg.locator("[data-rs]").first
        say(btn.count() > 0, "差异行有「处置」按钮")
        btn.click()
        pg.wait_for_timeout(400)
        say(pg.locator("#rs-row").is_visible(), "处置面板展开")
        pg.fill("#rs-note", "UI 自检：通道少记，按通道对账")
        s.shot("r203-b-resolve-panel")
        pg.click('[data-res="accept_provider"]')
        done = False
        for _ in range(40):
            pg.wait_for_timeout(400)
            if "已处置" in pg.inner_text("body"):
                done = True
                break
        say(done, "点「以通道账为准」后提示已处置")
        pg.wait_for_timeout(2200)

        # 切到「已核销」过滤器，看结案记录
        pg.click('[data-f="resolved"]')
        pg.wait_for_timeout(1600)
        txt2 = pg.inner_text("body")
        say("已核销" in txt2 and "以通道账为准" in txt2, "已核销列表里能看到处置结论")
        s.shot("r203-c-resolved")

    print("\n".join(OUT))
    print("RESULT %s" % ("PASS" if ok_all else "FAIL"))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print("\n".join(OUT))
        print("RESULT FAIL (exception)")
