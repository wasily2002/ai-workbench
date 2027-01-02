# -*- coding: utf-8 -*-
"""R262：副驾页与首页对话统一 —— 渲染器只留一份（/hud/md.js），助手侧不再套气泡与头像。"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COPILOT = os.path.join(ROOT, "hud", "copilot.html")
MDJS = os.path.join(ROOT, "hud", "md.js")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def test_copilot_uses_shared_renderer():
    html = _read(COPILOT)
    assert '<script src="/hud/md.js"></script>' in html, "副驾页必须加载共用渲染器"
    # 自己那份渲染器（function inline / function md / tableHtml）不许回来
    assert "function md(src)" not in html
    assert "function tableHtml(" not in html
    assert "const BLOCK = /^(\\s*$" not in html
    assert "window.WBMD.render" in html, "md() 必须转调 WBMD.render"


def test_shared_renderer_still_exports():
    js = _read(MDJS)
    assert "window.WBMD = { render, inline, esc }" in js


def test_assistant_message_has_no_bubble_or_avatar():
    html = _read(COPILOT)
    assert 'class="ava"' not in html, "消息 DOM 里不再有「我/AI」头像"
    # 助手侧气泡必须透明、无边框、整栏宽
    css = re.search(r"\.msg\.assistant \.bubble\{([^}]*)\}", html)
    assert css, "缺少 .msg.assistant .bubble 样式"
    body = css.group(1).replace(" ", "")
    assert "background:transparent" in body
    assert "border:0" in body
    assert "padding:0" in body
    assert "13.5px/1.78" in body, "正文行高字号要与首页对话一致"
    # 用户侧仍是右对齐气泡
    assert re.search(r"\.msg\.user \.bubble\{[^}]*background", html)
