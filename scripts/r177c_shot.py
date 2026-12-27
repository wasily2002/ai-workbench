"""R177c 截图：真实 163 邮箱已收信（POP3 兜底）后的列表与正文。"""
import sys, time
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE

with wb_session(1440, 900, "r177c") as s:
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => !!window.__mail")
    s.wait("() => document.querySelectorAll('#list .row').length > 0")
    time.sleep(1.0)
    print("accounts:", s.js("() => JSON.stringify(window.__mail.cfg.accounts.map(a => [a.email, a.recv_via, a.secret_set]))"))
    print("list-rows:", s.js("() => document.querySelectorAll('#list .row').length"))
    s.shot("a-list")

    s.page.click("#list .row >> nth=0")
    time.sleep(2.5)
    s.shot("b-open")
    print("subject:", s.js("() => document.querySelector('#read h3').innerText"))

    # 挑一封 GitHub CI 的（HTML 正文长）
    s.js("() => { const r=Array.from(document.querySelectorAll('#list .row')).find(e=>/Run failed|ci/.test(e.innerText)); if(r) r.click(); }")
    time.sleep(2.5)
    s.shot("c-ci")

    s.page.click("#accBtn")
    time.sleep(1.2)
    s.shot("d-acc")
    print("acc-card:", s.js("() => document.querySelector('#accList .acc').innerText.replace(/\\n+/g,' | ').slice(0,260)"))
print("DONE")
