# -*- coding: utf-8 -*-
"""R250 截图：邮件页补齐后的七个面（对 8065 演示实例，浏览器窗口不外弹）。

    $env:WB_BASE='http://127.0.0.1:8065'
    $env:WB_SHOT_DIR='D:\wbshots'
    .\.venv\Scripts\python.exe scripts\r250_shot.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from scripts.wb_shot import BASE, wb_session  # noqa: E402


def main():
    with wb_session(width=1500, height=940, tag="r250", gpu=False) as s:
        p = s.page
        p.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
        p.wait_for_function("() => window.__mail && window.__mail.list.length > 0", timeout=30000)
        p.wait_for_timeout(600)

        # a) 收件箱：列表 + 右边读一封带图的信
        ids = s.js("window.__mail.list.map(m => m.id)")
        s.js("window.__mail.openMsg(%d)" % ids[0])
        p.wait_for_timeout(700)
        s.shot("a-inbox")

        # b) 写信：富文本工具栏 + 默认签名已带 + 收件人补全在弹出
        s.js("window.__mail.openCompose({to:'', subject:'铝件 200 件报价（第 4 版）'})")
        p.wait_for_timeout(400)
        p.click("#cTo")
        p.type("#cTo", "xu", delay=90)
        p.wait_for_timeout(700)
        s.shot("b-compose")

        # c) 列表右键菜单
        p.keyboard.press("Escape")
        s.js("document.querySelectorAll('.modal.on').forEach(m=>m.classList.remove('on'))")
        p.wait_for_timeout(200)
        s.js("""(() => {
          const row = document.querySelector('#list .row:nth-child(3)');
          const r = row.getBoundingClientRect();
          row.dispatchEvent(new MouseEvent('contextmenu', {bubbles:true, clientX: r.left+120,
            clientY: r.top+18}));
        })()""")
        p.wait_for_timeout(350)
        s.shot("c-ctx")
        s.js("document.getElementById('ctx').classList.remove('on')")

        # d) 附件预览（图片）
        atts = s.js("""(() => { const m = window.__mail.list.find(x=>x.has_att); return m ? m.id : 0; })()""")
        s.js("window.__mail.openMsg(%d)" % atts)
        p.wait_for_timeout(600)
        aid = s.js("""(() => { const b = document.querySelector('[data-prev]'); return b ? +b.dataset.prev : 0; })()""")
        s.js("window.__mail.previewAtt(%d)" % aid)
        p.wait_for_timeout(900)
        s.shot("d-preview")
        s.js("document.getElementById('mPrev').classList.remove('on')")

        # e) 签名管理
        p.click("#sigBtn")
        p.wait_for_timeout(600)
        s.shot("e-signature")
        s.js("document.getElementById('mSig').classList.remove('on')")

        # f) 邮件头详情
        s.js("window.__mail.openHeaders(%d)" % ids[0])
        p.wait_for_timeout(500)
        s.shot("f-headers")
        s.js("document.getElementById('mHead').classList.remove('on')")

        # g) 垃圾箱：还原 / 彻底删除 / 清空
        s.js("(() => { const f=[...document.querySelectorAll('.fold[data-f]')].find(x=>x.dataset.f==='trash'); f && f.click(); })()")
        p.wait_for_timeout(700)
        s.shot("g-trash")

        # h) 阅读窗格在下
        s.js("(() => { const f=[...document.querySelectorAll('.fold[data-f]')].find(x=>x.dataset.f==='inbox'); f && f.click(); })()")
        p.wait_for_timeout(500)
        p.select_option("#paneSel", "bottom")
        p.wait_for_timeout(400)
        s.js("window.__mail.openMsg(%d)" % ids[1])
        p.wait_for_timeout(600)
        s.shot("h-pane-bottom")
        p.select_option("#paneSel", "right")
    print("shots done ->", "D:\\wbshots")


if __name__ == "__main__":
    main()
