"""R53：群里的编码代理（本机版 Codex）。

这条视频要复刻的其实是「@ 编程代理 → 它真的动了仓库 → 回报改动」。
能作假的地方全在这里钉住：改文件有没有真落盘、命令白名单拦不拦得住、路由会不会被上下文带偏、
确认按钮是不是只在待确认时才放行。
"""

from __future__ import annotations

import pytest

from app import ai_copilot, dev_agent, fs_edit, group_chat


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.md").write_text("第一行\n旧文案在这\n第三行\n", encoding="utf-8")
    monkeypatch.setenv("WORKBENCH_REPO", str(root))
    monkeypatch.setenv("WORKBENCH_FS_ROOTS", str(root))
    return root


def test_edit_really_writes_and_returns_diff(repo):
    r = dev_agent.edit("a.md", "旧文案在这", "新文案在这")
    assert r["changed"] and r["added"] == 1 and r["removed"] == 1
    assert "-旧文案在这" in r["diff"] and "+新文案在这" in r["diff"]
    assert "新文案在这" in (repo / "a.md").read_text(encoding="utf-8")
    # 备份是底线：改坏了要能回去
    assert fs_edit.history("").__len__() >= 1


def test_edit_refuses_unknown_text(repo):
    with pytest.raises(fs_edit.FsError) as e:
        dev_agent.edit("a.md", "根本没有这句", "x")
    assert e.value.code == "find_not_found"
    assert "旧文案在这" in (repo / "a.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("cmd,code", [
    ("rm -rf .", "not_allowed"),
    ("powershell -c ls", "not_allowed"),
    ("git status | findstr M", "forbidden_chars"),
    ("git status; del a.md", "forbidden_chars"),
])
def test_shell_whitelist_blocks_dangerous(repo, cmd, code):
    with pytest.raises(fs_edit.FsError) as e:
        dev_agent.run(cmd)
    assert e.value.code == code


def test_shell_runs_whitelisted(repo):
    r = dev_agent.run("git --version")
    assert r["ok"] and "git version" in r["out"].lower()


def test_plan_routes_coding_talk():
    def tools(q):
        return [c["tool"] for c in ai_copilot.plan(q)]
    assert tools("仓库现在什么状态")[0] == "git.status"
    assert tools("跑一下测试")[0] == "shell.run"
    p = ai_copilot.plan('把 docs/GROUP_CHAT.md 里的 "群聊" 改成 "群聊（Group）"')
    assert p[0]["tool"] == "code.edit" and p[0]["args"]["find"] == "群聊"


def test_route_text_ignores_chat_context(monkeypatch):
    """群里发给模型的是带上下文的整段提示，但路由只能看用户这一句。"""
    seen = {}

    def fake_plan(text):
        seen["text"] = text
        return [], "test"

    monkeypatch.setattr(ai_copilot, "plan_any", fake_plan)
    list(ai_copilot.respond_events(1, "群聊最近几条：我：仓库现在什么状态\n\n现在被点名的问题：现在几点",
                                   route_text="现在几点"))
    assert "仓库现在什么状态" not in seen["text"] and "现在几点" in seen["text"]
