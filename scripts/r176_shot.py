import json
import os
import sys
import time

sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE

with wb_session(1440, 900, "r176") as s:
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => !!window.__mail")
    time.sleep(1.2)
    s.shot("a-empty")

    s.page.click("#accBtn")
    time.sleep(0.6)
    s.shot("b-acc")

    s.page.fill("#aEmail", "you@qq.com")
    s.page.fill("#aLabel", "张三")
    s.page.fill("#aSecret", "xxxxxx")
    time.sleep(0.3)
    s.shot("c-acc-form")
    s.js("() => document.querySelector('#mAcc .x').click()")
    time.sleep(0.4)

    s.page.click("#compose")
    time.sleep(0.5)
    s.js("""() => {
      const inp = document.getElementById('cTo');
      inp.value = 'friend@example.com';
      inp.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    }""")
    s.page.fill("#cSub", "关于 R176 邮件链路")
    s.page.fill("#cBody", "你好，\n\n这封信是从工作台里用他自己邮箱的 SMTP 发出去的。")
    time.sleep(0.4)
    s.shot("d-compose")
    s.js("() => document.querySelector('#mCompose .x').click()")

    s.page.click("#frBtn")
    time.sleep(0.8)
    s.page.fill("#fEmail", "friend@example.com")
    s.page.fill("#fName", "老李")
    s.page.click("#fAdd")
    time.sleep(1.0)
    s.shot("e-friends")

    print("config:", json.dumps(s.js("() => window.__mail.cfg.accounts"), ensure_ascii=False))
    print("nav:", s.js("() => Array.from(document.querySelectorAll('#hudNav a')).map(a => a.textContent.trim()).join('|')"))
print("DONE")
