# -*- coding: utf-8 -*-
"""R261 取证之二：真丢了文件时的「人话卡片」（用一条临时记录触发，看完就删）+ 图片 inline。"""
import sqlite3
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

DB = r"D:\ai-workbench-data\index\metadata.db"
TMP_NAME = "缺失示例.xlsx"


def seed():
    c = sqlite3.connect(DB)
    cur = c.execute(
        "INSERT INTO mail_atts(msg_id, filename, mime, size, path) VALUES(?,?,?,?,?)",
        (195, TMP_NAME,
         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", 1234,
         r"D:\ai-workbench-data\mail_atts\195\99-missing.xlsx"))
    c.commit()
    rid = cur.lastrowid
    c.close()
    return rid


def drop(rid):
    c = sqlite3.connect(DB)
    c.execute("DELETE FROM mail_atts WHERE id=?", (rid,))
    c.commit()
    c.close()


rid = seed()
print("临时附件 id", rid)
try:
    with wb_session(width=1440, height=900, tag="r261") as s:
        page = s.page
        page.goto(BASE + "/hud/mail.html")
        page.wait_for_timeout(4000)
        # 第一行就是带 QT 报价的那封（msg 195）
        page.click("#list .row")
        page.wait_for_timeout(1200)
        for b in page.query_selector_all("[data-prev]"):
            if TMP_NAME in (b.text_content() or ""):
                b.click()
                break
        page.wait_for_timeout(1500)
        s.shot("d-gone")
        print(s.js("""() => {
          const b = document.querySelector('#pBody');
          return {txt: b.textContent.slice(0,180), hasJson: /\\{\\\"detail\\\"/.test(b.textContent),
                  refetchBtn: !!b.querySelector('[data-refetch]'), pre: !!b.querySelector('pre')};
        }"""))

        # 图片附件：先关掉上一个弹层，再列表逐行找一封带 .png 的
        page.click("#mPrev [data-close]")
        page.wait_for_timeout(400)
        for i in range(40):
            rows = page.query_selector_all("#list .row")
            if i >= len(rows):
                break
            try:
                rows[i].click()
            except Exception:
                continue      # 列表重渲染会让旧句柄失效，重取即可
            page.wait_for_timeout(800)
            hit = [e for e in page.query_selector_all("[data-prev]")
                   if (e.text_content() or "").lower().endswith(".png")]
            if hit:
                hit[0].click()
                page.wait_for_timeout(1500)
                s.shot("e-image")
                print("图片行", i, s.js("() => !!document.querySelector('#pBody img')"))
                break
finally:
    drop(rid)
    print("临时记录已删除")
