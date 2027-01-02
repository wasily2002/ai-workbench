# -*- coding: utf-8 -*-
"""R261 取证：邮箱页点附件「直接看」——xlsx 变表格、图片 inline、真丢了给人话卡片。"""
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

XLSX_HINT = "QT-261227-001"


def open_msg_with(att_tag, page):
    """列表里逐行点开，直到正文里出现带 att_tag 的附件行。"""
    rows = page.query_selector_all("#list .row")
    for i, r in enumerate(rows[:30]):
        r.click()
        page.wait_for_timeout(900)
        if page.query_selector(f"[data-prev]"):
            names = page.eval_on_selector_all(
                "[data-att] .an", "els => els.map(e => e.textContent)")
            if any(att_tag in (n or "") for n in names):
                return i, names
    return -1, []


with wb_session(width=1440, height=900, tag="r261") as s:
    page = s.page
    page.goto(BASE + "/hud/mail.html")
    page.wait_for_timeout(4000)
    s.shot("a-mail-list")

    idx, names = open_msg_with(XLSX_HINT, page)
    print("命中行", idx, names)
    if idx >= 0:
        # 点 xlsx 那一行

        page.eval_on_selector_all(
            "[data-att]", "els => els.map(e => e.dataset.att)")
        btns = page.query_selector_all("[data-att] .an")
        print("按钮文案", page.eval_on_selector_all(
            "[data-att] button", "els => els.map(e => e.textContent)"))
        for b in btns:
            nid = b.get_attribute("data-prev")
            nm = b.text_content()
            if XLSX_HINT in (nm or ""):
                b.click()
                break
        page.wait_for_timeout(2500)
        s.shot("b-sheet")
        print("预览标题", s.js("() => document.getElementById('pTitle').textContent"))
        print("表格", s.js("""() => {
          const t = document.querySelector('.vtbl');
          if (!t) return 'no table';
          return {rows: t.querySelectorAll('tr').length,
                  head: t.querySelectorAll('th').length,
                  firstCell: t.querySelector('td, th') ? t.querySelector('td, th').textContent : '',
                  cls: t.className, bodyTag: t.querySelector('tbody tr td') ? 'td' : 'none'};
        }"""))
        print("原始 JSON 泄露？", s.js(
            "() => /file_gone|\\\"detail\\\"/.test(document.getElementById('pBody').textContent)"))

        # 再点图片附件
        for b in page.query_selector_all("[data-prev]"):
            nm = b.text_content() or ""
            if nm.lower().endswith(".png"):
                b.click()
                page.wait_for_timeout(1800)
                s.shot("c-image")
                print("图片", s.js(
                    "() => !!document.querySelector('#pBody img')"))
                break
    print("done")
