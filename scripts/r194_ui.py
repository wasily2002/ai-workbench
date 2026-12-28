# -*- coding: utf-8 -*-
"""R194 取证 A：副驾输入框（豆包式）+ 自我升级提案卡（确认 → 生效 → 回滚）。"""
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
        pg.goto(BASE + "/hud/copilot.html", wait_until="networkidle")
        pg.wait_for_timeout(1200)

        # ① 输入框：+ / 🎤 / 深度思考 / 发送键（灰→亮）
        for sel, name in (("#plus", "+ 聚合"), ("#mic", "语音"), ("#deep", "深度思考"), ("#send", "发送")):
            say("输入框有" + name, pg.locator(sel).count() == 1)
        off = pg.eval_on_selector("#send", "el => el.classList.contains('on')")
        pg.fill("#input", "测试发送键高亮")
        pg.wait_for_timeout(150)
        on = pg.eval_on_selector("#send", "el => el.classList.contains('on')")
        say("空内容时发送键是灰的、有字变亮", (not off) and on, "off=%s on=%s" % (off, on))
        pg.fill("#input", "")
        pg.wait_for_timeout(100)

        # ② 点「+」→ 聚合菜单展开（截图）
        pg.click("#plus")
        pg.wait_for_timeout(350)
        shown = pg.eval_on_selector("#pmenu", "el => el.classList.contains('show')")
        items = pg.eval_on_selector_all("#pmenu button", "els => els.length")
        say("「+」展开聚合菜单", shown and items >= 6, "%d 项" % items)
        pg.screenshot(path=str(SHOT / "r194-a-plus.png"), full_page=False)
        pg.keyboard.press("Escape")
        pg.click("#stream", position={"x": 60, "y": 60})
        pg.wait_for_timeout(200)

        # ③ 说一句升级指令 → 出提案卡（不生效）
        # 先点「新对话」，别把测试消息塞进用户的历史会话里（R194 踩过的坑）
        pg.click("#newChat")
        pg.wait_for_timeout(1200)
        pg.fill("#input", "我要给你升级：以后我说找文件就是检索文件")
        pg.wait_for_timeout(120)
        pg.click("#send")
        pg.wait_for_selector(".upc", timeout=45000)
        t = " ".join(pg.inner_text(".upc").split())
        say("提案卡出现", "自我升级提案" in t, t[:90])
        say("提案写明还没生效", "还没生效" in pg.inner_text("#stream"))
        pg.locator(".upc").scroll_into_view_if_needed()
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(SHOT / "r194-b-proposal.png"), full_page=False)
        new_sid = pg.evaluate("() => localStorage.getItem('wb_ai_sid')")
        print("   本次测试会话 id:", new_sid)

        # ④ 确认生效
        pg.click(".upc [data-a='ok']")
        pg.wait_for_selector(".upc-ok", timeout=20000)
        say("确认后才生效", "已生效" in pg.inner_text(".upc"), " ".join(pg.inner_text(".upc").split())[-70:])
        pg.locator(".upc").scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(SHOT / "r194-c-applied.png"), full_page=False)

        # ⑤ 回滚
        pg.click(".upc [data-a='back']")
        pg.wait_for_timeout(2500)
        say("可一键回滚", "已回滚" in pg.inner_text(".upc"), " ".join(pg.inner_text(".upc").split())[-50:])

        say("页面无 JS 报错", not errs, str(errs[:2]))

    print("RESULT R194-UI-OK" if OK else "RESULT R194-UI-FAIL")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
