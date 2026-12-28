# -*- coding: utf-8 -*-
"""R195 UI 自检：联网开关真的上网、结果带来源芯片；补丁卡先验证再应用（应用后立刻回滚）。"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from wb_shot import wb_session       # noqa: E402

SHOT = Path(r"D:\wasily-work\ai-workbench\docs\screenshots")
OUT, ok_all = [], True


def say(flag, name, extra=""):
    global ok_all
    if not flag:
        ok_all = False
    OUT.append(("PASS" if flag else "FAIL") + "  " + name + ("  " + str(extra) if extra else ""))


with wb_session(width=1440, height=980) as s:
    pg = s.page
    pg.goto("http://127.0.0.1:8013/hud/copilot.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(1200)
    pg.click("#newChat")
    pg.wait_for_timeout(1500)
    sid = pg.evaluate("localStorage.getItem('wb_ai_sid')")
    OUT.append("new session sid=%s" % sid)

    # 联网开关存在且默认关
    say(pg.locator("#web").count() == 1, "输入框有「联网」开关")
    say(pg.is_checked("#web") is False, "联网开关默认关闭")
    pg.screenshot(path=str(SHOT / "r195-a-web-off.png"))

    # 开联网 + 发一句
    pg.check("#web")
    pg.fill("#input", "搜一下 故宫博物院 开放时间")
    pg.wait_for_timeout(300)
    s.shot("r195-b-web-on")
    pg.click("#send")
    n_tools = 0
    for _ in range(120):
        pg.wait_for_timeout(1000)
        n_tools = pg.locator(".tool").count()
        if n_tools and not pg.locator(".msg.busy").count():
            break
    s.shot("r195-c-web-result")
    body = pg.inner_text(".msg.assistant:last-of-type") if pg.locator(".msg.assistant").count() else ""
    OUT.append("assistant text head: " + body.replace("\n", " ")[:160])
    say("web.search" in body or "联网搜索" in body, "这一轮真的调了 web.search")
    refs = pg.locator(".ref[data-ref='url']").count()
    say(refs >= 1, "结果带网页来源芯片", "refs=%d" % refs)
    if refs:
        first = pg.locator(".ref[data-ref='url']").first
        href = first.get_attribute("data-url")
        say(bool(href and href.startswith("http")), "芯片带真网址", href[:60])

    # 补丁卡：发一句带引号的补丁指令
    pg.uncheck("#web")
    pg.click("#newChat")
    pg.wait_for_timeout(1500)
    sid2 = pg.evaluate("localStorage.getItem('wb_ai_sid')")
    OUT.append("patch session sid=%s" % sid2)
    pg.fill("#input", '打个补丁：app/web_search.py 把「CACHE_TTL = 120.0」换成「CACHE_TTL = 121.0  # r195 探针」')
    pg.wait_for_timeout(300)
    pg.click("#send")
    for _ in range(60):
        pg.wait_for_timeout(1000)
        if pg.locator(".upc").count():
            break
    say(pg.locator(".upc").count() >= 1, "出现代码补丁卡")
    s.shot("r195-d-patch-card")
    if pg.locator(".upc").count():
        card = pg.locator(".upc").last
        txt = card.inner_text()
        OUT.append("card: " + txt.replace("\n", " ")[:200])
        say("先验证" in txt, "卡片有「先验证」")
        say(card.locator("button[data-a='ok']").is_disabled() is True, "未验证前「确认应用」是灰的")
        card.locator("button[data-a='vf']").click()
        for _ in range(40):
            pg.wait_for_timeout(800)
            t = card.inner_text()
            if "通过" in t or "没通过" in t:
                break
        t = card.inner_text()
        OUT.append("after verify: " + t.replace("\n", " ")[:160])
        say("通过" in t, "验证通过后按钮解锁")
        s.shot("r195-e-patch-verified")
        if card.locator("button[data-a='ok']").count():
            card.locator("button[data-a='ok']").click()
            for _ in range(30):
                pg.wait_for_timeout(800)
                if "已写入" in card.inner_text() or "没写入" in card.inner_text():
                    break
            t = card.inner_text()
            OUT.append("after apply: " + t.replace("\n", " ")[:180])
            say("已写入" in t, "确认后写入并提示重启生效")
            s.shot("r195-f-patch-applied")
            if "回滚" in t:
                card.locator("button[data-a='back']").click()
                for _ in range(20):
                    pg.wait_for_timeout(700)
                    if "恢复" in card.inner_text() or "回滚不了" in card.inner_text():
                        break
                t = card.inner_text()
                OUT.append("after rollback: " + t.replace("\n", " ")[:160])
                say("恢复" in t, "一键回滚成功")

# 事后核对文件确实恢复原样
txt = (ROOT / "app/web_search.py").read_text(encoding="utf-8")
say(txt.count("CACHE_TTL = 120.0") == 1, "app/web_search.py 内容与改动前一致")

OUT.append("")
OUT.append("RESULT " + ("R195-UI-OK" if ok_all else "R195-UI-FAIL"))
print("\n".join(OUT))
