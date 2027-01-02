# -*- coding: utf-8 -*-
"""R262 取证：副驾页跟首页统一 —— 助手侧无气泡、无「我/AI」头像，正文走共用 md.js。"""
import json
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

with wb_session(width=1440, height=900, tag="r262") as s:
    page = s.page
    errs = []
    page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errs.append("pageerror: " + str(e)))
    page.goto(BASE + "/hud/copilot.html")
    page.wait_for_timeout(3500)
    s.shot("a-fresh")

    # 点开第一个历史会话，看真实消息排版
    items = page.query_selector_all(".sitem")
    print("会话数", len(items))
    if items:
        items[0].click()
        page.wait_for_timeout(3500)
    s.shot("b-thread")

    print(json.dumps(page.evaluate("""() => {
      const a = document.querySelector('.msg.assistant .bubble');
      const u = document.querySelector('.msg.user .bubble');
      const avas = [...document.querySelectorAll('.msg .ava')].filter(e => getComputedStyle(e).display !== 'none');
      const md = document.querySelector('.msg.assistant .md');
      const cs = a ? getComputedStyle(a) : null;
      return {
        assistant: a ? {bg: cs.backgroundColor, border: cs.borderTopWidth, pad: cs.padding,
                        font: cs.fontSize + '/' + cs.lineHeight, width: Math.round(a.getBoundingClientRect().width)} : null,
        user: u ? {bg: getComputedStyle(u).backgroundColor, right: Math.round(
                   u.getBoundingClientRect().right === 0 ? 0 : u.getBoundingClientRect().right)} : null,
        visibleAvatars: avas.length,
        mdTags: md ? [...new Set([...md.querySelectorAll('*')].map(e => e.tagName.toLowerCase()))].slice(0, 12) : [],
        mdHasStar: md ? /\\*\\*/.test(md.textContent) : null,
        wbmd: typeof window.WBMD,
      };
    }"""), ensure_ascii=False))
    print("console errors:", errs[:5])
print("done")
