# -*- coding: utf-8 -*-
"""R260：首页对话按豆包式排版（助手侧无气泡 + Markdown 真渲染）。

这一轮是纯前端改动，但有两个**可回归**的点必须钉住：
1. 渲染器必须是那一份共用实现（hud/md.js），否则下次谁再动 composer 就又退回 textContent；
2. 助手回复必须走渲染器，不能再出现 `ans.textContent = acc` —— 就是它把 **加粗** 原样露出来的。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HUD = ROOT / "hud"


def test_md_js_is_a_real_renderer():
    src = (HUD / "md.js").read_text(encoding="utf-8")
    assert "window.WBMD" in src, "渲染器要挂在 window.WBMD 上，别的页面才复用得到"
    for need in ("function render", "function inline", "function tableHtml", "```"):
        assert need in src, f"渲染器缺少 {need}"


def test_home_loads_md_before_composer():
    html = (HUD / "home.html").read_text(encoding="utf-8")
    assert '/hud/md.js' in html, "首页必须加载共用渲染器"
    assert html.index('/hud/md.js') < html.index('/hud/composer.js'), \
        "md.js 要在 composer.js 之前，否则首帧渲染拿不到 WBMD"


def test_composer_renders_markdown_not_textcontent():
    src = (HUD / "composer.js").read_text(encoding="utf-8")
    assert "window.WBMD" in src, "助手消息要走共用渲染器"
    assert "ans.textContent = acc" not in src, "这一句就是 ** 星号裸露的根因，不能回来"
    assert "setMd(ans" in src and "flushMd(ans)" in src, "流式要合帧渲染，收尾要 flush"


def test_composer_assistant_side_has_no_bubble():
    src = (HUD / "composer.js").read_text(encoding="utf-8")
    block = src[src.index(".wbt .m.a{"):src.index(".wbt .m.a{") + 260]
    assert "background:transparent" in block, "助手侧不套气泡（豆包的做法），背景要透明"
    assert "border:0" in block
