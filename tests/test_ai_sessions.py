"""R37：把副驾做成"能长期用的对话"，而不是一刷新就断的流水。

R24 有了流式与确认条，但对话本身不能改名、不能删、不能搜、不能重新生成——
用户攒了十几条会话之后，侧栏只是一列「新对话」。这里测的是那四件事的语义。
"""

import pytest

from app import ai_copilot


def _mk(title="新对话"):
    s = ai_copilot.create_session(title)
    return s["id"]


def test_rename_rejects_blank_and_missing(client):
    sid = _mk()
    h = {"X-User-Id": "1"}
    assert client.patch(f"/api/ai/sessions/{sid}", json={"title": "  "}, headers=h).status_code == 400
    ok = client.patch(f"/api/ai/sessions/{sid}", json={"title": "算力账本那次"}, headers=h)
    assert ok.status_code == 200 and ok.json()["title"] == "算力账本那次"
    assert client.patch("/api/ai/sessions/999999", json={"title": "x"}, headers=h).status_code == 404


def test_search_hits_title_and_body(client):
    sid = _mk("高海拔瓦片")
    ai_copilot.add_user_message(sid, "帮我把 700 900 那块瓦片发出去")
    h = {"X-User-Id": "1"}
    by_title = client.get("/api/ai/sessions", params={"q": "高海拔"}, headers=h).json()["sessions"]
    by_body = client.get("/api/ai/sessions", params={"q": "700 900"}, headers=h).json()["sessions"]
    assert sid in [s["id"] for s in by_title]
    assert sid in [s["id"] for s in by_body], "用户记得的是那句话，不是标题"
    assert client.get("/api/ai/sessions", params={"q": "根本不存在的词xyz"}, headers=h).json()["sessions"] == []


def test_delete_removes_messages_and_second_delete_404(client):
    sid = _mk("待删")
    ai_copilot.add_user_message(sid, "一句话")
    ai_copilot._save_assistant(sid, "一句回答", {"elapsed_ms": 1, "tools": []})
    h = {"X-User-Id": "1"}
    assert len(ai_copilot.history(sid)) == 2
    d = client.delete(f"/api/ai/sessions/{sid}", headers=h)
    assert d.status_code == 200 and d.json()["messages"] == 2
    assert ai_copilot.history(sid) == []
    assert client.delete(f"/api/ai/sessions/{sid}", headers=h).status_code == 404
    assert client.get(f"/api/ai/sessions/{sid}", headers=h).status_code == 404


def test_drop_last_assistant_keeps_user_turn(client):
    """重新生成只丢上一版答案，不能把用户那句话一起吃掉。"""
    sid = _mk("重生成")
    ai_copilot.add_user_message(sid, "工作台里有什么")
    ai_copilot._save_assistant(sid, "第一版答案", {"elapsed_ms": 1, "tools": []})
    gone = ai_copilot.drop_last_assistant(sid)
    assert gone
    rows = ai_copilot.history(sid)
    assert [r["role"] for r in rows] == ["user"]
    assert ai_copilot.drop_last_assistant(sid) == 0, "没有答案时不该报错"


def test_stream_regen_without_text_reuses_last_user_turn(client):
    sid = _mk("regen")
    h = {"X-User-Id": "1"}
    ai_copilot.add_user_message(sid, "有哪些世界")
    ai_copilot._save_assistant(sid, "旧答案", {"elapsed_ms": 1, "tools": []})
    r = client.post(f"/api/ai/sessions/{sid}/stream", json={"regen": True}, headers=h)
    assert r.status_code == 200
    body = r.text
    assert '"type": "done"' in body or '"type":"done"' in body
    rows = ai_copilot.history(sid)
    users = [x for x in rows if x["role"] == "user"]
    assert len(users) == 1, "重新生成不该多出一条用户消息"
    assert not any(x["content"] == "旧答案" for x in rows), "旧答案应被替换而不是并存"


def test_stream_regen_without_history_is_400(client):
    sid = _mk("空会话")
    assert client.post(f"/api/ai/sessions/{sid}/stream", json={"regen": True},
                       headers={"X-User-Id": "1"}).status_code == 400


def test_page_ships_markdown_renderer_and_controls():
    """页面能力也要有断言：markdown、停止、重新生成、会话搜索——缺一个就不算"优秀对话工作台"。

    R262 起 Markdown 渲染器不是副驾私有的了：实现全在 `hud/md.js`（`window.WBMD`），
    副驾只转调。所以这里分两处断言：渲染能力在 md.js，交互控件仍在 copilot.html。
    """
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "hud"
    html = (root / "copilot.html").read_text(encoding="utf-8")
    md = (root / "md.js").read_text(encoding="utf-8")
    for token in ["function render(", "codeBlock", "tableHtml"]:
        assert token in md, f"md.js 缺少 {token}"
    assert '<script src="/hud/md.js"></script>' in html, "copilot.html 没加载共用渲染器"
    assert "WBMD.render" in html, "copilot.html 的 md() 没有转调 WBMD.render"
    for token in ["data-act=\"regen\"", "id=\"stop\"", "abortCtl.abort()",
                  "id=\"q\"", "window.__ai", "localStorage.setItem(SID_KEY"]:
        assert token in html, f"copilot.html 缺少 {token}"
