# -*- coding: utf-8 -*-
"""R194 取证 B：设置页的「自我升级」与「版本与升级」两块。"""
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

    with wb_session(width=1440, height=1200) as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/hud/settings.html", wait_until="networkidle")
        pg.wait_for_timeout(1600)

        say("有「自我升级」卡", pg.locator("#suList").count() == 1)
        n = pg.eval_on_selector_all("#suList .row2", "els => els.length")
        say("提案历史有内容", n >= 1, "%d 条" % n)
        say("列的出状态", any(k in pg.inner_text("#suList") for k in ("已生效", "等确认", "已回滚", "已取消")))
        pg.locator("#suList").scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(SHOT / "r194-d-settings.png"), full_page=False)

        # 版本卡
        say("有「版本与升级」卡", pg.locator("#vShort").count() == 1)
        short = pg.inner_text("#vShort")
        say("显示当前版本", "d2" in short or "R1" in short, short)
        pg.locator("#vCheck").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.click("#vCheck")
        pg.wait_for_timeout(1000)
        # 网络不通时会等到 fetch 超时（约 45~60 s）
        try:
            pg.wait_for_function(
                "() => { const t = document.getElementById('vMsg').textContent;"
                " return /已是最新|落后远端|查不了/.test(t); }", timeout=120000)
        except Exception:
            pass
        msg = pg.inner_text("#vMsg")
        say("查更新有明确结论（不静默）", any(k in msg for k in ("已是最新", "落后远端", "查不了")), msg[:90])
        pg.screenshot(path=str(SHOT / "r194-e-version.png"), full_page=False)

        say("页面无 JS 报错", not errs, str(errs[:2]))

    print("RESULT R194-UI2-OK" if OK else "RESULT R194-UI2-FAIL")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
