# -*- coding: utf-8 -*-
"""R199 界面自检：设置页长记忆卡（条数/检索/列表）+ 副驾里「你还记得」真召回、
「记住 x」出确认条后落库。

服务必须带同一个 WB_LONGMEM_DB 启动，否则页面读的是真实记忆库。
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

DB = r"D:\wbshots\r199_ui.db"
os.environ["WB_LONGMEM_DB"] = DB

from wb_shot import wb_session            # noqa: E402
from app import long_memory as LM         # noqa: E402

BASE = "http://127.0.0.1:8013"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


# 预置：清库 + 三条记忆
LM.clear(keep_pinned=False)
LM.remember("我的车床是 2019 年的沈阳机床 CAK4085，卡盘 8 寸", pinned=True)
LM.remember("公司报价默认按 8 小时一班、加工费 85 元每小时算")
LM.remember("客户博世那边要求公差按 GB/T 1804-m")
OUT.append("预置条数: %s" % LM.stats().get("rows"))

with wb_session(width=1440, height=1000) as s:
    pg = s.page

    # ---- 1. 设置页：长记忆卡 ----
    pg.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
    okp = False
    for _ in range(18):             # 这一页并发好几路请求，首屏 2.6 s 不一定够，轮询更稳
        pg.wait_for_timeout(700)
        if pg.inner_text("#lmPill").strip() not in ("—", "无响应"):
            okp = True
            break
    say(okp, "长记忆卡加载出来了")
    pill = pg.inner_text("#lmPill")
    say("记得 3 条" in pill, "长记忆卡显示条数", pill)
    rows = pg.inner_text("#lmRows")
    OUT.append("lmRows: " + rows)
    say("置顶 1" in rows, "标明置顶条数", rows)
    items = pg.locator("#lmList .kv").count()
    say(items >= 3, "列表里列出了条目", "%s 条" % items)
    pg.fill("#lmQ", "车床卡盘多大")
    pg.click("#lmSearch")
    pg.wait_for_timeout(1800)
    lst = pg.inner_text("#lmList")
    say("CAK4085" in lst, "在设置页里检索一句能命中车床那条", lst.replace("\n", " ")[:80])
    pg.locator("text=长记忆（跨会话）").scroll_into_view_if_needed()
    pg.wait_for_timeout(400)
    s.shot("r199-a-lm-settings")

    # ---- 2. 副驾：你还记得… ----
    pg.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(2200)
    pg.click("#newChat")            # 上一轮测试会话会被恢复，必须新开，否则截图里是旧对话
    pg.wait_for_timeout(1700)       # 新会话就绪需要一点时间：900 ms 时 send 会丢消息
    pg.fill("#input", "你还记得我车床卡盘多大吗")
    pg.click("#send")
    got = False
    for _ in range(60):
        pg.wait_for_timeout(700)
        t = pg.inner_text("body")
        if "CAK4085" in t:
            got = True
            break
    body = pg.inner_text("body")
    ans = " ".join([l for l in body.split("\n") if "CAK4085" in l or "长记忆" in l])[:200]
    OUT.append("recall answer: " + ans)
    say(got, "副驾里「你还记得…」真把记忆找出来了")
    try:
        pg.locator(".msg.assistant").last.scroll_into_view_if_needed()
        pg.wait_for_timeout(500)
    except Exception:
        pass
    s.shot("r199-b-lm-recall")

    # ---- 3. 副驾：记住 x → 确认 → 落库 ----
    pg.fill("#input", "记住：博世那边的报价按 12 小时一班算")
    pg.click("#send")
    confirm = False
    for _ in range(40):
        pg.wait_for_timeout(700)
        if pg.locator(".confirm").count():
            confirm = True
            break
    say(confirm, "「记住 x」出了确认条（不是直接写库）",
        pg.inner_text(".confirm").replace("\n", " ")[:80] if confirm else "")
    if confirm:
        s.shot("r199-c-lm-confirm")
        pg.click(".confirm button")
    done = False
    for _ in range(40):
        pg.wait_for_timeout(700)
        if "记住了" in pg.inner_text("body"):
            done = True
            break
    say(done, "确认后回执「记住了」")
    s.shot("r199-d-lm-remembered")

# 落库核对（直接查库，不靠页面文本）
hits = LM.recall("博世报价几小时一班", k=3).get("hits") or []
say(any("12 小时一班" in (h["text"] or "") for h in hits), "新记的那条真的进了库",
    hits[0]["text"][:40] if hits else "没命中")

OUT.append("")
OUT.append("RESULT " + ("R199-UI-OK" if ok_all else "R199-UI-FAIL"))
print("\n".join(OUT))
