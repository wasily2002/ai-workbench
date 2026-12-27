"""R177c 补截：已发送 + 打开刚 SMTP 发出去的自测信。"""
import sys, time
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE

with wb_session(1440, 900, "r177c") as s:
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => !!window.__mail")
    time.sleep(1.5)
    s.page.click("#side .fold >> nth=1")     # 已发送
    time.sleep(2)
    print("sent-rows:", s.js("() => document.querySelectorAll('#list .row').length"))
    s.page.click("#list .row >> nth=0")
    time.sleep(2.2)
    s.shot("e-sent")
    print("sent-subject:", s.js("() => (document.querySelector('#read h3')||{}).innerText"))
print("DONE")
