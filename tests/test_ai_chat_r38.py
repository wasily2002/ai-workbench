"""R38：对话层的四件"用得久了才需要"的事——置顶、反馈、改问重发、附件。

R37 把页面做成了对话工作台的样子，这一轮补的是它背后必须成立的行为：
置顶要真的排到最前；👍/👎 要真的落到那条消息上；改一句话重发不能留下半截历史；
附件要能被副驾真的读出来（而不是只把路径贴在气泡里）。
"""

import os
from pathlib import Path

import pytest

from app import ai_copilot, fs_edit


def _mk(title="新对话"):
    return ai_copilot.create_session(title)["id"]


def test_pin_puts_session_first_and_unpin_frees_it(client):
    a, b = _mk("早的"), _mk("晚的")
    h = {"X-User-Id": "1"}
    assert client.patch(f"/api/ai/sessions/{a}/pin", json={"pinned": True}, headers=h).status_code == 200
    ids = [s["id"] for s in client.get("/api/ai/sessions", headers=h).json()["sessions"]]
    assert ids[0] == a, "置顶的会话要被排到最前，哪怕它更旧"
    assert client.patch(f"/api/ai/sessions/{b}/pin", json={"pinned": False}, headers=h).status_code == 200
    assert client.patch("/api/ai/sessions/999999/pin", json={"pinned": True}, headers=h).status_code == 404


def test_feedback_lands_on_the_message(client):
    sid = _mk("反馈")
    ai_copilot.add_user_message(sid, "工作台里有什么")
    msg = ai_copilot._save_assistant(sid, "答案", {"elapsed_ms": 1, "tools": []})
    h = {"X-User-Id": "1"}
    assert client.post(f"/api/ai/messages/{msg['id']}/feedback", json={"score": 1}, headers=h).json()["feedback"] == 1
    assert ai_copilot.history(sid)[-1]["feedback"] == 1
    assert client.post(f"/api/ai/messages/{msg['id']}/feedback", json={"score": -1}, headers=h).json()["feedback"] == -1
    assert client.post(f"/api/ai/messages/{msg['id']}/feedback", json={"score": 0}, headers=h).json()["feedback"] == 0
    assert client.post(f"/api/ai/messages/{msg['id']}/feedback", json={"score": 7}, headers=h).status_code == 400
    user_mid = [m for m in ai_copilot.history(sid) if m["role"] == "user"][0]["id"]
    assert client.post(f"/api/ai/messages/{user_mid}/feedback", json={"score": 1},
                       headers=h).status_code == 404, "用户提问不该被点赞"


def test_truncate_drops_edited_turn_and_everything_after(client):
    sid = _mk("改问")
    m1 = ai_copilot.add_user_message(sid, "第一问")
    ai_copilot._save_assistant(sid, "第一答", {"elapsed_ms": 1, "tools": []})
    ai_copilot.add_user_message(sid, "第二问")
    ai_copilot._save_assistant(sid, "第二答", {"elapsed_ms": 1, "tools": []})
    h = {"X-User-Id": "1"}
    # 编辑第一问：after_id = m1.id - 1 → 第一问及之后全清
    assert client.post(f"/api/ai/sessions/{sid}/truncate", json={"after_id": m1["id"] - 1},
                       headers=h).json()["deleted"] == 4
    assert ai_copilot.history(sid) == []
    assert client.post(f"/api/ai/sessions/{sid}/truncate", json={"after_id": 0},
                       headers=h).status_code == 400


def test_upload_saves_file_and_refuses_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_copilot, "UPLOAD_DIR", tmp_path / "up")
    d = ai_copilot.save_upload(7, "说明.md", "# 附件\n内容\n".encode("utf-8"))
    assert Path(d["path"]).read_text(encoding="utf-8").startswith("# 附件")
    assert d["size"] == len("# 附件\n内容\n".encode("utf-8"))
    assert "7" in Path(d["path"]).parts, "按会话分目录，别都堆在一个文件夹里"
    with pytest.raises(ValueError):
        ai_copilot.save_upload(7, "big.bin", b"x" * (ai_copilot.MAX_UPLOAD + 1))
    with pytest.raises(ValueError):
        ai_copilot.save_upload(7, "empty.txt", b"")


def test_attachment_path_wins_over_search():
    """带附件时先读文件，并且不要再拿路径去全文检索。"""
    msg = ("看看这个\n\n附件：\n- r38-note.md → C:\\Users\\a\\.ai-workbench\\ai_uploads\\7\\1_r38-note.md")
    calls = ai_copilot._attachment_calls(msg)
    assert [c["tool"] for c in calls] == ["file.read"]
    assert calls[0]["args"]["path"].endswith("1_r38-note.md")
    plan, _ = ai_copilot.plan_any(msg)
    tools = [c["tool"] for c in plan]
    assert tools and tools[0] == "file.read"
    assert "files.search" not in tools


def test_upload_dir_is_readable_by_fs_edit(tmp_path, monkeypatch):
    """附件落在 ~/.ai-workbench/ai_uploads，必须真的能读——不然副驾只会说"不在授权根内"。"""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows 的 expanduser 认这个
    (tmp_path / ".ai-workbench" / "ai_uploads" / "7").mkdir(parents=True)
    f = tmp_path / ".ai-workbench" / "ai_uploads" / "7" / "a.md"
    f.write_text("附件正文\n", encoding="utf-8")
    monkeypatch.delenv("WORKBENCH_FS_ROOTS", raising=False)
    assert str(fs_edit.resolve_lenient(str(f))) == str(f)
    assert "附件正文" in fs_edit.read_text(str(f))["text"]


def test_page_ships_attach_pin_feedback_edit():
    from pathlib import Path as P
    html = (P(__file__).resolve().parents[1] / "hud" / "copilot.html").read_text(encoding="utf-8")
    # 上传入口后来从单独的 `#attach` 按钮改成了输入框左边的「+」菜单（`#plus` + `#pmenu` + `#file`），
    # 老断言一直钉着那个早就不存在的 id，属于测试跟不上实现。
    for token in ["id=\"plus\"", "id=\"pmenu\"", "id=\"file\"", "uploadFiles", "data-op=\"pin\"",
                  "data-act=\"up\"", "data-act=\"down\"",
                  "data-act=\"edit\"", "/truncate", "userHtml", "takeAttachments"]:
        assert token in html, f"copilot.html 缺少 {token}"
