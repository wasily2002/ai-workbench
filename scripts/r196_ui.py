# -*- coding: utf-8 -*-
"""R196 UI 自检：设置页「代码补丁」卡（空态→提案→验证→放弃）+ 联网开关记忆。"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from wb_shot import wb_session       # noqa: E402

BASE = "http://127.0.0.1:8013"
SHOT = Path(r"D:\wasily-work\ai-workbench\docs\screenshots")
OUT, ok_all = [], True


def say(flag, name, extra=""):
    global ok_all
    if not flag:
        ok_all = False
    OUT.append(("PASS" if flag else "FAIL") + "  " + name + ("  " + str(extra) if extra else ""))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


with wb_session(width=1440, height=1000) as s:
    pg = s.page

    # ---- 1. 联网开关记忆 ----
    pg.goto(BASE + "/hud/copilot.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(1200)
    pg.evaluate("localStorage.removeItem('wb_web')")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_timeout(1000)
    say(pg.is_checked("#web") is False, "没记忆时联网默认关")
    pg.check("#web")
    pg.wait_for_timeout(200)
    say(pg.evaluate("localStorage.getItem('wb_web')") == "1", "开联网即写入记忆")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_timeout(1000)
    say(pg.is_checked("#web") is True, "刷新后仍记住「开」")
    pg.screenshot(path=str(SHOT / "r196-a-web-remember.png"))
    pg.uncheck("#web")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_timeout(900)
    say(pg.is_checked("#web") is False, "记住「关」也生效")

    # ---- 2. 设置页：代码补丁卡（空态）----
    pg.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
    pg.wait_for_timeout(1800)
    say(pg.locator("text=代码补丁（改自己的源码）").count() == 1, "设置页有「代码补丁」卡")
    empty = pg.inner_text("#ptList")
    OUT.append("ptList head: " + empty.replace("\n", " ")[:110])
    say("还没有补丁记录" in empty or "打个补丁" in empty, "空态给了「怎么说一句话」的示例")
    pg.locator("#ptList").scroll_into_view_if_needed(); pg.wait_for_timeout(400)
    s.shot("r196-b-patch-empty")

    # ---- 3. 造一条真提案，看列表与按钮 ----
    p = post("/api/selfpatch/propose", {"edits": [
        {"path": "app/web_search.py", "find": "CACHE_TTL = 120.0", "replace": "CACHE_TTL = 60.0"}],
        "why": "R196 设置页自检：把搜索缓存从 120s 改到 60s"})
    say(p.get("ok") is True, "造出一条提案", "#%s" % (p.get("patch") or {}).get("id"))
    pid = (p.get("patch") or {}).get("id")
    pg.reload(wait_until="domcontentloaded")
    pg.wait_for_timeout(1800)
    txt = pg.inner_text("#ptList")
    OUT.append("ptList: " + txt.replace("\n", " ")[:200])
    say("app/web_search.py" in txt, "列表显示文件")
    say("CACHE_TTL = 60.0" in txt, "列表显示新文")
    say(pg.locator("#ptList [data-a='vf']").count() >= 1, "等确认的补丁有「先验证」")
    pg.locator("#ptList").scroll_into_view_if_needed(); pg.wait_for_timeout(400)
    s.shot("r196-c-patch-proposed")

    if pid:
        pg.locator("#ptList [data-a='vf']").first.click()
        for _ in range(30):
            pg.wait_for_timeout(700)
            if "已验证" in pg.inner_text("#ptList") or "没通过" in (pg.inner_text("#toast") or ""):
                break
        txt2 = pg.inner_text("#ptList")
        OUT.append("after verify: " + txt2.replace("\n", " ")[:160])
        say("已验证" in txt2, "点「先验证」后状态变「已验证」")
        say(pg.locator("#ptList [data-a='ok']").count() >= 1, "已验证的出现「确认应用」")
        pg.locator("#ptList").scroll_into_view_if_needed(); pg.wait_for_timeout(400)
        s.shot("r196-d-patch-verified")
        # 放弃，不留痕迹
        pg.locator("#ptList [data-a='no']").first.click()
        pg.wait_for_timeout(1200)
        txt3 = pg.inner_text("#ptList")
        OUT.append("after reject: " + txt3.replace("\n", " ")[:140])
        say("已放弃" in txt3, "点「不要」后状态变「已放弃」")

txt = (ROOT / "app/web_search.py").read_text(encoding="utf-8")
say("CACHE_TTL = 120.0" in txt, "全程没有动过 app/web_search.py 的真内容")

OUT.append("")
OUT.append("RESULT " + ("R196-UI-OK" if ok_all else "R196-UI-FAIL"))
print("\n".join(OUT))
