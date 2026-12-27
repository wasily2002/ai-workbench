"""R177c 补截：真信带附件的打开界面。"""
import sys, time
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE

with wb_session(1440, 900, "r177c") as s:
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => !!window.__mail")
    s.wait("() => document.querySelectorAll('#list .row').length > 0")
    print("rows:", s.js("() => document.querySelectorAll('#list .row').length"))
    print("unread-badge:", s.js("() => (document.getElementById('nUnread')||{}).innerText"))
    s.js("() => { const r=Array.from(document.querySelectorAll('#list .row')).find(e=>/附件自测/.test(e.innerText)); if(r) r.click(); }")
    s.wait("() => document.querySelectorAll('#read .att').length > 0")
    time.sleep(1.2)
    s.shot("f-att")
    print("atts:", s.js("() => Array.from(document.querySelectorAll('#read .att')).map(e=>e.innerText.replace(/\\n+/g,' ')).join(' ｜ ')"))
print("DONE")
