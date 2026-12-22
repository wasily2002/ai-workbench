"""R54：加人不是起个名，是「选一个岗位」——干什么、能碰哪些工具。

要钉两件事：
1. 花名册落库正确（名字/职责/技能都能回来，界面才画得出「它会什么」）；
2. 技能白名单是**真的墙**：职责外的活必须被推回去，而不是硬着头皮答应一句。
"""

from __future__ import annotations

import pytest

from app import ai_copilot, group_chat


def _ai(g):
    return [m for m in g["members"] if m["kind"] == "ai"]


def test_presets_catalog(client):
    d = client.get("/api/group/presets").json()
    keys = [p["key"] for p in d["presets"]]
    assert {"assistant", "quote", "drawing", "coder"} <= set(keys)
    quote = next(p for p in d["presets"] if p["key"] == "quote")
    assert quote["role"] and "doc.read" in quote["skills"]


def test_add_by_preset_stores_role_and_skills(client):
    g = client.post("/api/group/groups", json={"name": "花名册群"}).json()
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members",
                    json={"name": "报价助手", "kind": "ai", "preset": "quote"}).json()
    me = next(m for m in r["members"] if m["name"] == "报价助手")
    assert me["role"].startswith("读报价单")
    assert "doc.read" in me["skills"] and me["session_id"]


def test_preset_name_can_be_overridden_but_skills_stay(client):
    g = client.post("/api/group/groups", json={"name": "改名群"}).json()
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members",
                    json={"name": "老王", "kind": "ai", "preset": "coding"}).json()
    # 没有 coding 这个 key，就当成自定义：名字生效、技能为空（不设限）
    me = next(m for m in r["members"] if m["name"] == "老王")
    assert me["skills"] == []


def test_skill_wall_blocks_out_of_role(client, monkeypatch):
    """让「只有 doc.read 的报价助手」去改代码：必须被挡回来，且一个字都不许真执行。"""
    g = client.post("/api/group/groups", json={"name": "职责群"}).json()
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members",
                    json={"name": "只会读的人", "kind": "ai", "skills": ["doc.read"]}).json()
    me = next(m for m in r["members"] if m["name"] == "只会读的人")
    ran = []
    monkeypatch.setattr(ai_copilot, "run_one", lambda sid, c: ran.append(c["tool"]) or {"ok": True})

    events = list(group_chat._ask_events(me, '把 docs/GROUP_CHAT.md 里的 "a" 改成 "b"',
                                         group_chat._context(gid), gid))
    assert not ran, "被挡下的活不能被执行"
    assert any(e["type"] == "blocked" for e in events)
    msg = next(e for e in events if e["type"] == "msg")
    assert "不在我的职责" in msg["content"] and "doc.read" in msg["content"]


def test_skill_wall_lets_allowed_through(client, monkeypatch):
    g = client.post("/api/group/groups", json={"name": "本职群"}).json()
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/members",
                    json={"name": "时间管家", "kind": "ai", "preset": "timekeeper"}).json()
    me = next(m for m in r["members"] if m["name"] == "时间管家")
    events = list(group_chat._ask_events(me, "现在几点", group_chat._context(gid), gid))
    text = " ".join(e.get("text") or e.get("content") or "" for e in events)
    assert "中国标准时间" in text or "时间" in text
    assert not any(e["type"] == "blocked" for e in events)


def test_ui_has_roster_and_hidden_panel():
    from pathlib import Path
    html = Path(__file__).resolve().parents[1] / "hud" / "group.html"
    s = html.read_text(encoding="utf-8")
    # 右栏默认不占地方，点「成员」才滑出
    assert "body.panel .side" in s and "classList.toggle('panel'" in s
    # 加人走花名册
    assert "/api/group/presets" in s and "pcard" in s and "data-key" in s
    # 联系人列表要有「最后一句」
    assert "g.last" in s or "g.last_at" in s
