# -*- coding: utf-8 -*-
"""R260 取证：首页对话按豆包式排版（助手侧无气泡 + Markdown 真渲染 + 气泡只留用户侧）。"""
import sys
sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

ASK = "用 markdown 回我：一句带 **加粗** 的话，然后三点清单，最后一个两行的表格。"

with wb_session(width=1440, height=900, tag="r260") as s:
    s.page.goto(BASE + "/hud/home.html")
    s.page.wait_for_function("() => !!document.querySelector('#ask textarea')", timeout=30000)
    s.page.wait_for_timeout(800)
    s.shot("a-empty")

    # 真发一条，看流式渲染（用 evaluate 传参，Session.js 只收一个表达式）
    s.page.evaluate("""(t) => { const ta = document.querySelector('#ask textarea');
                     ta.value = t; ta.dispatchEvent(new Event('input')); }""", ASK)
    s.page.wait_for_timeout(300)
    s.js("() => document.querySelector('#ask .send').click()")
    s.page.wait_for_timeout(1500)
    s.shot("b-streaming")

    try:
        s.page.wait_for_function(
            """() => { const a = [...document.querySelectorAll('#thread .m.a')].pop();
                       return a && !a.classList.contains('busy') && a.querySelector('.md').children.length; }""",
            timeout=120000)
    except Exception as e:
        print("wait timeout:", e)
    s.page.wait_for_timeout(800)
    s.shot("c-answer")

    print(s.js("""() => {
      const u = document.querySelector('#thread .m.u');
      const a = [...document.querySelectorAll('#thread .m.a')].pop();
      const md = a && a.querySelector('.md');
      const th = document.querySelector('#thread');
      return {
        uW: u ? Math.round(u.getBoundingClientRect().width) : 0,
        aW: a ? Math.round(a.getBoundingClientRect().width) : 0,
        threadW: Math.round(th.getBoundingClientRect().width),
        threadH: Math.round(th.getBoundingClientRect().height),
        el: md ? [...md.querySelectorAll('*')].map(x => x.tagName).slice(0, 12) : [],
        raw: a ? (a._raw || '').slice(0, 60) : '',
        hasStar: a && md ? /\\*\\*/.test(md.innerHTML) : false,
      };
    }"""))
print("done")
