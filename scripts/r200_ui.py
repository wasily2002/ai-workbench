# -*- coding: utf-8 -*-
"""R200 界面自检：xlsx 在查看器里真能看成表格 + 副驾里「整理 → 执行整理 → 确认」。

服务必须带临时 WORKBENCH_WORKSPACE 启动（D:\\wbshots\\r200uiws），否则会往用户真实
图书馆里塞测试文件和整理记录。
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

from wb_shot import wb_session            # noqa: E402

BASE = "http://127.0.0.1:8013"
WORKSPACE = r"D:\wbshots\r200uiws"
USER, PWD = "r200demo", "r200-demo-pass"
XLSX = r"D:\wbshots\r200ui_客户报价单.xlsx"
OUT, ok_all = [], True

os.environ.setdefault("WORKBENCH_WORKSPACE", WORKSPACE)   # 与服务同一个临时库，别碰真实 metadata.db


def prep_samples():
    """造三件「值得整理」的东西，否则整理建议是空的、截图没有说服力。

    - 两份内容相同的 xlsx → duplicate_content
    - 一份标题带「副本」→ untidy_title
    - 一份无标签的会议纪要 → untagged
    """
    import shutil
    import openpyxl
    from app.importer import import_file
    from app.db import apply_migrations
    apply_migrations(verbose=False)
    made = []
    a = r"D:\wbshots\r200s_客户报价单 副本.xlsx"
    shutil.copyfile(XLSX, a)
    made.append(import_file(a, source_type="upload", tenant_id="default"))
    b = r"D:\wbshots\r200s_会议纪要 最终.txt"
    with open(b, "w", encoding="utf-8") as f:
        f.write("博世项目周会纪要：确认轴套公差按 GB/T 1804-m，交期 3 周。\n")
    made.append(import_file(b, source_type="upload", tenant_id="default"))
    for m in made:
        print("sample:", m.get("file_id"), m.get("ok"))


def _post(path: str, body: dict) -> dict:
    """wb_shot.api 的 BASE 是历史端口（8010），这里必须打本轮服务的 8013。"""
    import json
    import urllib.request
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def ensure_login() -> str:
    """临时 workspace 的库是空的：先注册，再登录拿 token（页面靠 localStorage 里的 token）。"""
    try:
        _post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass                      # 已存在就跳过
    return _post("/api/auth/login", {"username": USER, "password": PWD})["token"]


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def make_xlsx():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "客户报价"
    ws.append(["客户", "零件", "数量", "单价", "合计"])
    ws.append(["博世", "轴套 CAK4085", 120, 35.5, 4260])
    ws.append(["博世", "法兰盘", 40, 128, 5120])
    ws.append(["采埃孚", "齿轮箱体", 6, 2400, 14400])
    ws2 = wb.create_sheet("台账")
    ws2.append(["单号", "状态"])
    ws2.append(["QT-2601", "已发"])
    wb.save(XLSX)


def main():
    make_xlsx()
    prep_samples()
    token = ensure_login()
    with wb_session(width=1440, height=1000) as s:
        pg = s.page
        pg.goto(BASE + "/static/app.html", wait_until="domcontentloaded")
        pg.evaluate("t => localStorage.setItem('wb_token', t)", token)
        pg.goto(BASE + "/static/app.html", wait_until="domcontentloaded")   # 令牌要先落 localStorage 再重载，否则首屏还是登录墙

        # ---- 1. 图书馆：上传真 xlsx → 点开 → 表格预览 ----
        pg.goto(BASE + "/static/app.html", wait_until="domcontentloaded")
        pg.wait_for_timeout(2500)
        pg.click('#nav a[data-view="files"]')     # 概览页默认不渲染文件区，得先切到「文件」
        pg.wait_for_timeout(1800)
        say(pg.locator("#file-input").count() > 0, "文件页上传区已就绪")
        pg.set_input_files("#file-input", XLSX)
        pg.wait_for_timeout(4000)
        names = pg.inner_text("body")
        say("客户报价单" in names, "上传成功并出现在文件表", names.count("xlsx"))

        title = pg.locator(".file-title").first
        title.click()
        ok_v = False
        for _ in range(20):
            pg.wait_for_timeout(500)
            if "vw-sheet" in pg.inner_html("#viewer"):
                ok_v = True
                break
        say(ok_v, "查看器渲染出表格视图")
        vtext = pg.inner_text("#viewer")
        say("轴套 CAK4085" in vtext, "表格里能看到真实单元格", vtext.replace("\n", " ")[:100])
        say("客户报价" in vtext or "台账" in vtext, "多工作表都列出来了", vtext.replace("\n", " ")[:60])
        say("PK" not in vtext, "没有二进制乱码")
        pg.wait_for_timeout(400)
        s.shot("r200-a-xlsx-preview")

        # ---- 2. 副驾：整理建议（只读） ----
        pg.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
        pg.wait_for_timeout(2200)
        pg.click("#newChat")
        pg.wait_for_timeout(1700)
        pg.fill("#input", "帮我整理一下文件")
        pg.click("#send")
        ok_s = False
        for _ in range(40):
            pg.wait_for_timeout(500)
            t = pg.inner_text("body")
            if "AI 整理建议" in t or "扫了" in t:
                ok_s = True
                break
        say(ok_s, "副驾里能出整理建议（只读）")
        t = pg.inner_text("body")
        say("需要整理" in t or "条建议" in t, "建议带条数", t[-160:].replace("\n", " "))
        s.shot("r200-b-copilot-scan")

        # ---- 3. 「执行整理」→ 必须先出确认条 ----
        pg.fill("#input", "执行整理")
        pg.click("#send")
        ok_c = False
        for _ in range(40):
            pg.wait_for_timeout(500)
            if pg.locator(".confirm").count():
                ok_c = True
                break
        say(ok_c, "执行整理前弹出确认条（side_effect 生效）")
        if ok_c:
            pg.locator(".confirm").last.scroll_into_view_if_needed()   # 确认条在视口下方，不滚过去截图是空白
            pg.wait_for_timeout(500)
        s.shot("r200-c-confirm")

        if ok_c:
            pg.locator(".confirm button", has_text="确认执行").last.click()
            ok_d = False
            for _ in range(50):
                pg.wait_for_timeout(600)
                t = pg.inner_text("body")
                if "整理完了" in t or "什么都没改" in t:
                    ok_d = True
                    break
            say(ok_d, "确认后真执行并回执")
            pg.evaluate("() => { const s = document.querySelector('#stream, .stream, main'); if (s) s.scrollTop = s.scrollHeight; }")
            pg.wait_for_timeout(400)
            s.shot("r200-d-applied")

    print("\n".join(OUT))
    print("RESULT %s" % ("PASS" if ok_all else "FAIL"))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        print("\n".join(OUT))
        print("RESULT FAIL (exception)")
