"""R52 前端与入口：菜单里点得到，页面里那三件事都真的接线了。

只断言「实现过才会出现的标记」：不 @ 不说话的提示、@ 提示条、拉 AI 弹层、
以及窄屏导航把入口折进「更多」（否则手机上根本点不到群聊）。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "hud" / "group.html").read_text(encoding="utf-8")
NAV = (ROOT / "hud" / "nav.js").read_text(encoding="utf-8")


def test_nav_has_group_entry_and_narrow_folding():
    assert "['group.html', '群聊']" in NAV
    # 手机上前排只留 3 个，其余进「更多」——不然 11 个入口溢出屏幕被裁掉
    assert "CORE.slice(0, 3)" in NAV and "window.innerWidth <= 900" in NAV
    assert "dataset.narrow" in NAV


def test_page_wires_group_api():
    # R53 起发消息走流式端点（/stream），不再是一次性 /messages
    for frag in ('/api/group/groups', '/members', '/stream'):
        assert frag in HTML
    assert "window.__group" in HTML


def test_page_says_only_mentioned_ai_answers():
    assert "只有被 @ 的 AI 会开口" in HTML
    assert "@所有人 叫全体 AI" in HTML
    # @ 提示条要能一键插入点名
    assert "data-at=" in HTML and "renderMembers" in HTML


def test_bubble_whitespace_regression():
    """pre-wrap 挂在 .bub 上会把模板缩进画成空白，气泡里凭空多一大片——钉住它只在 .txt。"""
    css = HTML.split(".bub{", 1)[1].split("}", 1)[0]
    assert "pre-wrap" not in css
    assert ".bub .txt{white-space:pre-wrap}" in HTML
