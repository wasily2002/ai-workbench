# -*- coding: utf-8 -*-
r"""R204 界面取证：设置页「未成年人守护」——生日判定、监护人同意、成员绑定、拦截留痕。

跑在**临时库**服务上（8014，`D:\wbshots\r204uiws`），不碰真实库。
    $env:WORKBENCH_WORKSPACE='D:\wbshots\r204uiws'; $env:WB_CHUNKVEC='0'; $env:ALLOW_X_USER_ID='true'
    .\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8014
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

WS = r"D:\wbshots\r204uiws"
BASE = "http://127.0.0.1:8014"
USER, PWD = "r204demo", "r204-demo-pass"
OUT, ok_all = [], True

os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC"] = "0"
os.environ["ALLOW_X_USER_ID"] = "true"


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body, uid=None):
    h = {"Content-Type": "application/json"}
    if uid:
        h["X-User-Id"] = str(uid)
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def seed():
    """造一个群 + 两个真人成员（待绑定），并应用迁移。返回 (group_id, 演示成员 id)。"""
    from app.db import apply_migrations, get_conn
    apply_migrations(verbose=False)
    with get_conn() as c:
        r = c.execute("SELECT id FROM chat_members WHERE name='小周同学'").fetchone()
        if r:
            gid = c.execute("SELECT group_id FROM chat_members WHERE id=?", (r["id"],)).fetchone()["group_id"]
            return gid, r["id"]
        cur = c.execute("INSERT INTO chat_groups(name, topic) VALUES('R204 守护演示','未成年支付门禁')")
        gid = cur.lastrowid
        cur = c.execute("INSERT INTO chat_members(group_id, kind, name) VALUES(?, 'human', '小周同学')", (gid,))
        mid = cur.lastrowid
        c.execute("INSERT INTO chat_members(group_id, kind, name) VALUES(?, 'human', '临时游客')", (gid,))
        c.commit()
    return gid, mid


def main():
    from wb_shot import wb_session

    gid, mid = seed()
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from app.db import get_conn
    with get_conn() as c:
        uid = c.execute("SELECT id FROM users WHERE username=?", (USER,)).fetchone()["id"]

    kid_birth = date(date.today().year - 12, 3, 1).isoformat()

    with wb_session(width=1440, height=1150) as s:
        pg = s.page
        pg.goto(BASE + "/static/app.html", wait_until="domcontentloaded")
        pg.evaluate("t => localStorage.setItem('wb_token', t)", token)
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_timeout(2400)
        pg.click('#nav a[data-view="settings"]')
        pg.wait_for_timeout(2200)

        txt = pg.inner_text("body")
        say("未成年人守护" in txt, "设置页出现「未成年人守护」卡")
        say("下单那一刻" in txt, "卡片写明门禁在下单那一刻生效")
        say(pg.locator("#mn-body").count() > 0, "守护卡内容已渲染")

        # 1) 绑定一个群成员
        bind = pg.locator('[data-bind]:has-text("小周同学")').first
        say(bind.count() > 0, "「待绑定成员」里出现可点选的成员")
        bind.click()
        bound = False
        for _ in range(30):
            pg.wait_for_timeout(400)
            if "已绑定的群成员（1）" in pg.inner_text("#mn-body"):
                bound = True
                break
        say(bound, "点选后成员绑定成功（已绑定 1）")

        # 2) 生日 → 未成年档位
        pg.fill("#mn-bd", kid_birth)
        pg.click("#mn-bd-save")
        minor_ok = False
        for _ in range(30):
            pg.wait_for_timeout(400)
            t = pg.inner_text("#mn-body")
            if "未成年" in t and "¥50.00" in t and "¥200.00" in t:
                minor_ok = True
                break
        say(minor_ok, "12 岁生日保存后进入 8–16 档（单笔 ¥50 / 月 ¥200）")
        say("未同意" in pg.inner_text("#mn-body"), "此时监护人同意仍为未同意")
        s.shot("r204-a-minor-tier")

        # 3) 监护人同意
        pg.fill("#mn-gname", "周建国")
        pg.fill("#mn-gid", "440300198001011234")
        pg.fill("#mn-gcontact", "13800001111")
        pg.click("#mn-gsave")
        agree = False
        for _ in range(30):
            pg.wait_for_timeout(400)
            if "已同意" in pg.inner_text("#mn-body"):
                agree = True
                break
        say(agree, "提交监护人同意后 KPI 变「已同意」")
        s.shot("r204-b-guardian-consent")

        # 4) 真下单：50 元过、120 元被拒（门禁在最前面，120 的那笔根本不留订单）
        ok50 = post("/api/pay/topup", {"group_id": gid, "member_id": mid, "cents": 5000})
        say(ok50.get("status") == "created" and ok50.get("minor", {}).get("tier") == "8_16",
            "界面外真下单 50 元通过并带档位", str(ok50.get("minor"))[:70])
        post("/api/pay/mock/pay", {"order_no": ok50.get("order_no")})
        blocked = None
        try:
            post("/api/pay/topup", {"group_id": gid, "member_id": mid, "cents": 12000})
        except urllib.error.HTTPError as e:
            blocked = e.read().decode()
        say(blocked is not None and "per_order_limit" in blocked, "120 元在同一链路被拒", str(blocked)[:60])

        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_timeout(2200)
        pg.click('#nav a[data-view="settings"]')
        pg.wait_for_timeout(2400)
        t2 = pg.inner_text("#mn-body")
        say("最近拦截（1）" in t2 or "最近拦截（2）" in t2, "刷新后拦截表有记录")
        say("超过单笔限额" in t2, "拦截原因翻成中文「超过单笔限额」")
        say("¥120.00" in t2, "拦截记录带被拒金额 ¥120.00")
        say("¥50.00" in t2 and "¥150.00" in t2, "已支付 50 元后本月已用/剩余按账号口径更新")
        s.shot("r204-c-blocked-trail")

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
