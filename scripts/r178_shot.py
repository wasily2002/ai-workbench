# -*- coding: utf-8 -*-
"""R178 取证：商机看板 / 抽屉 / 生成报价单 / 邮件页入口。

只读页面，不发信（发送已在 r178_flow/r178_verify 里真跑过，免得再污染邮箱）。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wb_shot import BASE, login, wb_session  # noqa: E402

TAG = "r178"
tok = login()
print("token ok", bool(tok))

with wb_session(width=1440, height=900, tag=TAG) as s:
    # 1) 看板
    s.page.goto(BASE + "/hud/crm.html", wait_until="domcontentloaded")
    s.page.evaluate("t => localStorage.setItem('wb_token', t)", tok)
    s.page.reload(wait_until="domcontentloaded")
    s.wait("() => document.querySelectorAll('#board .card').length > 0", timeout_ms=30000)
    print("cards:", s.js("() => document.querySelectorAll('#board .card').length"))
    print("kpi:", s.js("() => ['#kOpen','#kWon','#kDue','#kClients'].map(i=>document.querySelector(i).textContent).join(' | ')"))
    s.shot("a-board")

    # 2) 抽屉：点第一张卡
    s.page.click("#board .card")
    s.wait("() => document.getElementById('drawer').classList.contains('on')")
    s.wait("() => document.querySelectorAll('#qBody tr').length > 0")
    print("drawer title:", s.js("() => document.getElementById('dTitleX').textContent"))
    time.sleep(0.4)
    s.shot("b-drawer")

    # 3) 报价区：补成三项明细→生成报价单（覆盖同编号文件，不影响邮箱）
    s.js("""(() => {
      const body = document.getElementById('qBody');
      const add = document.getElementById('qAdd');
      add.click(); add.click();
      const rows = [...body.querySelectorAll('tr')];
      const data = [['200','38.5'], ['1','1200'], ['200','4.2']];
      rows.forEach((tr, i) => {
        tr.querySelector('.q-qty').value = (data[i] || ['', ''])[0];
        tr.querySelector('.q-price').value = (data[i] || ['', ''])[1];
        tr.querySelector('.q-spec').value = tr.querySelector('.q-spec').value || '一次性 / 阳极氧化';
      });
      return rows.length;
    })()""")
    s.page.click("#qMake")
    s.wait("() => /已生成/.test(document.getElementById('qInfo').textContent)", timeout_ms=25000)
    print("qInfo:", s.js("() => document.getElementById('qInfo').textContent"))
    s.js("() => { const d=document.querySelector('#drawer .db'); d.scrollTop = document.getElementById('qTable').offsetTop - 120; }")
    time.sleep(0.4)
    s.shot("c-quote")

    # 4) 抽屉底：时间线 + 客户来信
    s.js("() => { const d=document.querySelector('#drawer .db'); d.scrollTop = d.scrollHeight; }")
    time.sleep(0.4)
    s.shot("d-timeline")

    # 5) 新建商机弹层（顺带验证客户下拉有货）
    s.page.keyboard.press("Escape")
    s.page.click("#btnDeal")
    s.wait("() => document.getElementById('mDeal').classList.contains('on')")
    print("client opts:", s.js("() => document.getElementById('dClient').options.length"))
    time.sleep(0.3)
    s.shot("e-newdeal")
    s.page.keyboard.press("Escape")

    # 6) 邮件页右上入口
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => !!window.__mail", timeout_ms=25000)
    time.sleep(0.5)
    s.shot("f-mail-entry")
    print("crm link:", s.js("() => { const a=[...document.querySelectorAll('.bar a')].find(x=>x.textContent.includes('商机')); return a ? a.getAttribute('href') : 'MISSING'; }"))

    # 7) 邮件列表里的报价单信（带附件）
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => document.querySelectorAll('#list .row').length > 0", timeout_ms=30000)
    s.js("""(() => {
      const rows=[...document.querySelectorAll('#list .row')];
      const hit=rows.find(r=>r.textContent.includes('报价单 QT-'));
      if (hit) hit.click();
      return hit ? hit.textContent.slice(0,40) : 'none';
    })()""")
    time.sleep(1.0)
    s.wait("() => { const r=document.getElementById('read'); return r && !/读取中/.test(r.textContent) && r.textContent.length > 40; }", timeout_ms=25000)
    s.shot("g-mail-quote")

print("RESULT SHOT-OK")
