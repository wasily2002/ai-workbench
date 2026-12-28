# -*- coding: utf-8 -*-
"""R193 取证：插件页的「从 GitHub 找技能」区 —— 缺口 → 检索 → 候选打分 → 采纳 → 配接口。

不 mock 任何接口，全走真服务 + 真 GitHub。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE = os.environ.get("WB_BASE", "http://127.0.0.1:8013")
SHOT = Path(os.environ.get("WB_SHOT_DIR", r"D:\wbshots"))
SHOT.mkdir(parents=True, exist_ok=True)
OK = True


def say(name, ok, detail=""):
    global OK
    if not ok:
        OK = False
    print(("[OK]   " if ok else "[FAIL] ") + name + ("  " + detail if detail else ""))


def main() -> int:
    from wb_shot import wb_session

    with wb_session(width=1440, height=980) as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/hud/plugins.html", wait_until="networkidle")
        pg.wait_for_timeout(900)

        # ① 首屏：缺口清单 + 候选 + 已采纳三块都在
        gaps = pg.eval_on_selector_all("#gapList .row", "els => els.length")
        say("缺口清单有内容", gaps >= 1, "%d 条" % gaps)
        pg.screenshot(path=str(SHOT / "r193-a-mine.png"), full_page=False)

        # ② 按缺口自动找（真联网）
        pg.click("text=按缺口自动找")
        pg.wait_for_function("() => /来源|失败|未检索/.test(document.getElementById('mineVia').textContent)",
                             timeout=150000)
        via = pg.inner_text("#mineVia")
        cands = pg.eval_on_selector_all("#candList .row", "els => els.length")
        say("检索返回并标注来源", "来源" in via, via)
        say("候选已渲染", cands >= 3, "%d 条" % cands)
        first = pg.inner_text("#candList .row")
        print("   首条候选:", " ".join(first.split())[:110])
        say("候选带打分依据", "为什么是它" in pg.inner_text("#candList"))
        pg.locator("#candList").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(SHOT / "r193-b-search.png"), full_page=False)

        # ③ 采纳第一条 → 已采纳区出现、能配接口
        before = pg.eval_on_selector_all("#extList .row", "els => els.length")
        pg.click("#candList .row button.primary")
        pg.wait_for_function("(n) => document.querySelectorAll('#extList .row').length > n",
                             arg=before, timeout=20000)
        after = pg.eval_on_selector_all("#extList .row", "els => els.length")
        say("采纳后进已采纳区", after > before, "%d → %d" % (before, after))
        say("已采纳带中文触发词", "中文触发词" in pg.inner_text("#extList"))
        pg.screenshot(path=str(SHOT / "r193-c-adopt.png"), full_page=False)

        # ④ 配接口表单（只要弹开、有地址框和保存钮）
        pg.click("#extList .row button:has-text('配接口')")
        pg.wait_for_timeout(400)
        has_url = pg.eval_on_selector_all("#extList input[placeholder^='https']", "els => els.length")
        say("配接口表单可展开", has_url >= 1, "%d 个地址框" % has_url)
        pg.screenshot(path=str(SHOT / "r193-d-http.png"), full_page=False)

        say("页面无 JS 报错", not errs, str(errs[:2]))


    print("RESULT R193-UI-OK" if OK else "RESULT R193-UI-FAIL")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
