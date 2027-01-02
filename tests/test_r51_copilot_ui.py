"""R51 前端：对话页要真的能做这两件事。

页面里的字符串断言容易被写成「只要提过就算」——这里挑的是**只有实现了才会出现的标记**：
markdown 表格的类名与判定函数、会话级模型的分支（PATCH 会话而不是全局）。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "hud" / "copilot.html").read_text(encoding="utf-8")
# R262：副驾不再自带渲染器，Markdown 统一走工作台共用的一份 /hud/md.js
MD = (ROOT / "hud" / "md.js").read_text(encoding="utf-8")


def test_markdown_tables_are_rendered():
    assert "isTableSep" in MD and "tableHtml" in MD
    assert '<script src="/hud/md.js"></script>' in HTML, "副驾没加载共用渲染器"
    assert 'class="md-tbl"' in MD and ".tblwrap" in HTML
    # 表格必须在段落兜底之前被拦下，否则会先被当成一段文字
    assert MD.index("isTableRow(ln) && i + 1 < lines.length") < MD.index("if ((m = ln.match(/^(#{1,6})")


def test_session_model_picker_is_session_scoped():
    assert "/model`" in HTML.replace("${sessionId}/model", "/model")
    assert "本会话用哪个权重" in HTML
    assert "跟随默认" in HTML
    # 会话切换要带上它自己的模型，否则徽标会一直显示上一个会话的
    assert "sessionModel = (d.session && d.session.model)" in HTML


def test_model_popup_does_not_cover_the_sidebar():
    """弹层曾经 left:128px 压在侧栏「新对话」上，点模型先点到了按钮。"""
    css = HTML.split(".mpop{", 1)[1].split("}", 1)[0]
    assert "right:16px" in css and "left:auto" in css
    assert "z-index:200" in css
