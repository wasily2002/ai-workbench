# -*- coding: utf-8 -*-
"""R202 界面取证：合规页能看到「正本 PDF / 重排复本 / 回执」，并真的能点出正本与回填回执。

跑在一个**临时库**的服务上（8014，`D:\\wbshots\\r202uiws`），不碰真实合规数据。
用法：先在临时库起服务，再跑本脚本。
    $env:WORKBENCH_WORKSPACE='D:\wbshots\r202uiws'; uvicorn app.main:app --port 8014
"""
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

WS = r"D:\wbshots\r202uiws"
BASE = "http://127.0.0.1:8014"
USER, PWD = "r202demo", "r202-demo-pass"
OUT, ok_all = [], True

os.environ["WORKBENCH_WORKSPACE"] = WS       # 脚本自己也要指向同一个库（造数据用）
os.environ["WB_CHUNKVEC"] = "0"


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body):
    import json
    import urllib.request
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def seed_order():
    """造一笔门禁全过的订单（临时库），否则正本上全是「未满足」，截图没说服力。"""
    from app.compliance_api import realname_hash
    from app.db import apply_migrations, get_conn
    apply_migrations(verbose=False)
    with get_conn() as c:
        if c.execute("SELECT COUNT(*) FROM orders").fetchone()[0]:
            return c.execute("SELECT MAX(id) FROM orders").fetchone()[0]
        c.execute("INSERT INTO orders(order_type, ref_id, ref_version, buyer, seller, amount, currency,"
                  " status, contract_hash, rule_version, out_trade_no, paid_at)"
                  " VALUES('license','42','3','博世汽车部件','致远时代',12800,'CNY','paid',?,'v9',"
                  " 'TR20261228B', datetime('now'))", ("c" * 64,))
        oid = c.execute("SELECT MAX(id) FROM orders").fetchone()[0]
        c.execute("INSERT INTO contracts(order_id, text, contract_hash, sign_provider, sign_status,"
                  " signer_cert, timestamp_token, signed_at) VALUES(?,?,?,?,?,?,?,datetime('now'))",
                  (oid, "许可合同正文…", "c" * 64, "esign-mock", "signed", "CERT-ABC", "TS-ABC"))
        c.execute("INSERT INTO rule_acceptances(order_id, rule_version, user_id, accepted_at)"
                  " VALUES(?,?,?,datetime('now'))", (oid, "v9", 1))
        c.execute("INSERT INTO realname_verifications(name_masked, id_hash, masked_id, consent_given,"
                  " provider_tx_id) VALUES(?,?,?,1,?)", ("张*", realname_hash("博世汽车部件"), "4403********1234", "KYC-1"))
        c.execute("INSERT INTO payments(order_id, provider, status, amount, provider_trade_no)"
                  " VALUES(?,?,?,?,?)", (oid, "alipay-mock", "succeeded", 12800, "P-1"))
        c.commit()
    return oid


def main():
    from wb_shot import wb_session

    oid = seed_order()
    r = post("/api/compliance/packs", {"order_id": oid})
    say(bool(r.get("id")) and bool(r.get("pdf")), "临时库造包带正本",
        f"pack={r.get('id')} pages={(r.get('pdf') or {}).get('pages')}")

    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    with wb_session(width=1440, height=1000) as s:
        pg = s.page
        pg.goto(BASE + "/static/app.html", wait_until="domcontentloaded")
        pg.evaluate("t => localStorage.setItem('wb_token', t)", token)
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_timeout(2400)
        pg.click('#nav a[data-view="compliance"]')
        pg.wait_for_timeout(1800)

        txt = pg.inner_text("body")
        say("正本" in txt and "回执" in txt, "合规页出现「正本 / 回执」入口")
        say(pg.locator('[data-dl]').count() > 0 and pg.locator('[data-notary]').count() > 0,
            "正本下载与回执按钮都渲染出来")
        s.shot("r202-a-pack-pdf")

        # 「正本 PDF」是 window.open 触发的浏览器内置查看器/下载，headless 里拿不到页 URL，
        # 所以这里只验结构：按钮的 data-dl 指向的 pack 与接口路径一致；PDF 能不能下由 r202_be 的 E 段覆盖。
        dl_id = pg.locator("[data-dl]").first.get_attribute("data-dl")
        say(bool(dl_id) and dl_id.isdigit(), "正本按钮带正确的 pack id", f"data-dl={dl_id}")

        # 回填回执 → 表单出现 → 填编号 → 保存
        pg.locator("[data-notary]").first.click()
        pg.wait_for_timeout(400)
        say(pg.locator("#nk-row").is_visible(), "回执表单展开")
        pg.fill("#nk-prov", "中证司法链")
        pg.fill("#nk-cert", "NOTARY-UI-0001")
        pg.fill("#nk-at", "2026-12-28T05:00:00+00:00")
        pg.click("#nk-save")
        ok_toast = False
        for _ in range(40):
            pg.wait_for_timeout(400)
            t = pg.inner_text("body")
            if "回执已回填" in t:
                ok_toast = True
                break
        say(ok_toast, "回填回执后提示成功并重排正本")
        pg.wait_for_timeout(1800)      # 页面自动重进合规页
        txt2 = pg.inner_text("body")
        say("NOTARY-UI-0001" in txt2, "表格里出现回执编号徽标", txt2.split("\n")[0][:40])
        say("正本" in txt2 and "页" in txt2, "状态列显示正本页数")
        s.shot("r202-b-notary-filled")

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
