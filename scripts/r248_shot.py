# -*- coding: utf-8 -*-
"""R248 截图：设置页（邮件账号 / 邮箱驱动）+ 邮箱对话页。

卡片级截图用 locator.screenshot（整页截图滚动取样不可靠，设置页很长）。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.wb_shot import BASE, wb_session  # noqa: E402


def main():
    with wb_session(width=1500, height=1000, tag="r248", gpu=False) as s:
        # ① 设置页：邮件账号卡（新增的账号管理）
        s.page.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
        s.wait("() => document.querySelectorAll('#mailList .kv').length > 0", timeout_ms=20000)
        s.wait("() => document.getElementById('dvPill').textContent.indexOf('已开启') >= 0",
               timeout_ms=20000)
        s.shot("a-settings")
        s.page.locator("#mailList").first.scroll_into_view_if_needed()
        s.page.screenshot(path=str(s.shot("b-mailcard")), animations="disabled")

        # ② 邮箱对话页：会话列表 + 线程
        s.page.goto(BASE + "/hud/mailchat.html", wait_until="domcontentloaded")
        s.wait("() => document.querySelectorAll('.conv').length >= 3", timeout_ms=20000)
        s.shot("c-mailchat")
        s.page.locator(".conv").first.click()
        s.wait("() => document.querySelectorAll('.msg').length > 0", timeout_ms=15000)
        s.shot("d-thread")

        # ③ 设置页：邮箱驱动对话卡
        s.page.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
        s.wait("() => document.getElementById('dvPill').textContent.indexOf('已开启') >= 0",
               timeout_ms=20000)
        s.page.locator("#dvMode").first.scroll_into_view_if_needed()
        s.page.screenshot(path=str(s.shot("e-driver")), animations="disabled")


if __name__ == "__main__":
    main()
