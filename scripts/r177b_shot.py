"""R177b 截图：邮件页账号未连通提示 + 账号弹层「怎么拿授权码」步骤 + 补填授权码入口 + 设置页指引。"""
import sys, time
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE

with wb_session(1440, 900, "r177b") as s:
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => !!window.__mail")
    time.sleep(1.5)
    s.shot("a-home")
    print("home:", s.js("() => document.querySelector('#read .empty').innerText.replace(/\\n+/g,' | ').slice(0,120)"))

    s.page.click("#accBtn")
    time.sleep(1.0)
    s.shot("b-acc")
    print("acc-card:", s.js("() => document.querySelector('#accList .acc').innerText.replace(/\\n+/g,' | ').slice(0,200)"))

    # 展开「补填授权码」输入行（不填任何东西）
    s.page.click("[data-sec]")
    time.sleep(0.6)
    s.shot("c-sec")
    print("sec-slot:", s.js("() => !!document.querySelector('[data-ssave]')"))

    # 切到 163 看分步指引
    s.page.select_option("#aProv", "163")
    time.sleep(0.6)
    s.shot("d-guide163")
    print("guide:", s.js("() => document.getElementById('aGuide').innerText.replace(/\\n+/g,' | ')"))
    s.js("() => document.querySelector('#mAcc .x').click()")
    time.sleep(0.4)

    s.page.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
    time.sleep(1.8)
    s.shot("e-settings")
print("DONE")
