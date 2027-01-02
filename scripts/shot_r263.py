# -*- coding: utf-8 -*-
"""R263 取证：① .xls 附件能直接看（临时记录，看完就删）② 合规面板里「备案号怎么拿」的说明
③ 首页不再挂已删的驾驶舱入口。"""
import os
import shutil
import sqlite3
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

DB = r"D:\ai-workbench-data\index\metadata.db"
SRC = r"D:\wasily-work\ai-workbench\tests\fixtures\xls_sample.xls"
DST_DIR = r"D:\ai-workbench-data\mail_atts\195"
DST = os.path.join(DST_DIR, "99-r263-工序卡.xls")
NAME = "工序卡.xls"


def seed():
    os.makedirs(DST_DIR, exist_ok=True)
    shutil.copy(SRC, DST)
    c = sqlite3.connect(DB)
    cur = c.execute(
        "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
        (195, NAME, "application/vnd.ms-excel", os.path.getsize(DST), DST))
    c.commit(); c.close()
    return cur.lastrowid


def drop(rid):
    c = sqlite3.connect(DB)
    c.execute("DELETE FROM mail_atts WHERE id=?", (rid,))
    c.commit(); c.close()
    try:
        os.remove(DST)
    except OSError:
        pass


rid = seed()
print("临时附件 id", rid)
try:
    with wb_session(width=1440, height=900, tag="r263") as s:
        page = s.page
        page.goto(BASE + "/hud/mail.html")
        page.wait_for_timeout(4200)
        page.click("#list .row")
        page.wait_for_timeout(1200)
        for b in page.query_selector_all("[data-prev]"):
            if NAME in (b.text_content() or ""):
                b.click()
                break
        page.wait_for_timeout(2000)
        s.shot("a-xls")
        print(page.evaluate("""() => {
          const t = document.querySelector('#pBody .vtbl');
          return {title: document.getElementById('pTitle').textContent,
                  tabs: [...document.querySelectorAll('#pBody [data-sht]')].map(b => b.textContent),
                  rows: t ? t.querySelectorAll('tr').length : 0,
                  head: t ? [...t.querySelectorAll('th')].map(e => e.textContent) : [],
                  json: /\\{\"detail\"/.test(document.getElementById('pBody').textContent)};
        }"""))
        page.click("#mPrev [data-close]")

        # 合规面板
        page.goto(BASE + "/hud/chain3d.html")
        page.wait_for_timeout(4500)
        # 合规在「备案 · 合规」页签
        for b in page.query_selector_all("[data-tab]"):
            if "gov" in (b.get_attribute("data-tab") or ""):
                b.click()
                break
        page.wait_for_timeout(2500)
        s.shot("b-compliance")
        print(page.evaluate("""() => {
          const t = document.body.innerText;
          return {hasGuide: t.includes('这个号只能你去申请'), score: /([0-9]+\\/9)/.exec(t) ? /([0-9]+\\/9)/.exec(t)[1] : null};
        }"""))

        # 首页：驾驶舱按钮应没了
        page.goto(BASE + "/hud/home.html")
        page.wait_for_timeout(3000)
        s.shot("c-home")
        print("首页还挂着驾驶舱链接？", page.evaluate(
            "() => /\\/hud\\/index\\.html/.test(document.documentElement.innerHTML)"))
        print("首页有没有「进入 3D 世界」？", page.evaluate(
            "() => !!document.querySelector('[href*=\"universe3d.html?enter=1\"]')"))
finally:
    drop(rid)
    print("临时记录与临时文件已清理")
