"""R59：群任务卡（这件事到底做完了没有）。

群里 @AI 问十句，结论散在滚动条上面。任务卡把一条任务钉成一张卡：
谁接的、到哪一步、每句回答作为证据挂在下面。这里验三件事——
卡是消息、状态回表、聊天能自动进时间线。
"""

from __future__ import annotations

import pytest

from app import group_task
from app.db import get_conn


def _g(client, name="任务群"):
    return client.post("/api/group/groups", json={"name": name}).json()


def _human(g):
    return next(m for m in g["members"] if m["kind"] == "human")


def _ai(g):
    return next(m for m in g["members"] if m["kind"] == "ai")


def test_create_posts_task_message(client):
    g = _g(client)
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/tasks",
                    json={"title": "核对 3 号图纸", "brief": "给一份差异清单", "priority": "high"}).json()
    assert r["ok"] and r["task"]["status"] == "todo" and r["task"]["priority"] == "high"
    detail = client.get(f"/api/group/groups/{gid}").json()
    msg = next(m for m in detail["messages"] if m["id"] == r["message_id"])
    assert msg["kind"] == "task" and msg["media"]["task_id"] == r["task"]["id"]
    assert "核对 3 号图纸" in msg["content"]


def test_title_required(client):
    g = _g(client)
    gid = g["group"]["id"]
    assert client.post(f"/api/group/groups/{gid}/tasks", json={"title": "  "}).status_code == 400


def test_list_orders_doing_first(client):
    g = _g(client)
    gid = g["group"]["id"]
    a = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "A"}).json()["task"]
    b = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "B"}).json()["task"]
    client.patch(f"/api/group/groups/{gid}/tasks/{b['id']}", json={"status": "done"})
    client.patch(f"/api/group/groups/{gid}/tasks/{a['id']}", json={"status": "doing"})
    lst = client.get(f"/api/group/groups/{gid}/tasks").json()["tasks"]
    assert [t["title"] for t in lst] == ["A", "B"], "进行中的排最前，完成的垫底"
    only = client.get(f"/api/group/groups/{gid}/tasks?status=done").json()["tasks"]
    assert [t["title"] for t in only] == ["B"]


def test_update_status_and_bad_status(client):
    g = _g(client)
    gid = g["group"]["id"]
    t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "改状态"}).json()["task"]
    r = client.patch(f"/api/group/groups/{gid}/tasks/{t['id']}", json={"status": "blocked"}).json()
    assert r["task"]["status"] == "blocked" and r["task"]["status_label"] == "卡住了"
    assert client.patch(f"/api/group/groups/{gid}/tasks/{t['id']}",
                        json={"status": "瞎写"}).status_code == 400
    d = client.get(f"/api/group/groups/{gid}/tasks/{t['id']}").json()
    kinds = [e["kind"] for e in d["timeline"]]
    assert kinds[0] == "created" and "status" in kinds


def test_claim_moves_todo_to_doing(client):
    g = _g(client)
    gid = g["group"]["id"]
    ai = _ai(g)
    t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "我来接"}).json()["task"]
    r = client.post(f"/api/group/groups/{gid}/tasks/{t['id']}/claim",
                    json={"as_member": ai["id"]}).json()
    assert r["task"]["owner_mid"] == ai["id"] and r["task"]["status"] == "doing"
    assert ai["name"] in r["task"]["time" if False else "last"][-1]["text"]


def test_note_does_not_post_to_group(client):
    g = _g(client)
    gid = g["group"]["id"]
    t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "记一条"}).json()["task"]
    before = len(client.get(f"/api/group/groups/{gid}").json()["messages"])
    r = client.post(f"/api/group/groups/{gid}/tasks/{t['id']}/notes", json={"text": "孔位差 0.08"}).json()
    after = len(client.get(f"/api/group/groups/{gid}").json()["messages"])
    assert after == before, "随手记只进卡片，不刷群"
    assert r["task"]["last"][-1]["text"] == "孔位差 0.08"


def test_stream_with_task_links_question(client):
    g = _g(client)
    gid = g["group"]["id"]
    t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "连着说话"}).json()["task"]
    r = client.post(f"/api/group/groups/{gid}/stream",
                    json={"text": "先把清单列出来", "task_id": t["id"]})
    assert r.status_code == 200
    d = client.get(f"/api/group/groups/{gid}/tasks/{t['id']}").json()
    kinds = [e["kind"] for e in d["timeline"]]
    assert "ask" in kinds, "群里说的话要自动进这条任务的时间线"
    assert d["status"] == "doing", "有人已经在为它说话了，就不再是「还没人管」"


def test_stream_does_not_duplicate_human_message(client):
    """R53 起的老 bug：/stream 端点校验时也落库，导致每条消息存两遍。"""
    g = _g(client)
    gid = g["group"]["id"]
    client.post(f"/api/group/groups/{gid}/stream", json={"text": "只说一句"})
    msgs = client.get(f"/api/group/groups/{gid}").json()["messages"]
    assert sum(1 for m in msgs if m["role"] == "human") == 1


def test_reply_linked_into_timeline(client):
    g = _g(client)
    gid = g["group"]["id"]
    ai = _ai(g)
    t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "挂证据"}).json()["task"]
    m = client.post(f"/api/group/groups/{gid}/messages", json={"text": "看看图纸"}).json()["message"]
    group_task.link_message(gid, t["id"], m["id"], "reply", "尺寸都在公差内", ai["id"])
    d = client.get(f"/api/group/groups/{gid}/tasks/{t['id']}").json()
    ev = [e for e in d["timeline"] if e["kind"] == "reply"][0]
    assert ev["message_id"] == m["id"] and ev["name"] == ai["name"]


def test_unknown_task_404(client):
    g = _g(client)
    gid = g["group"]["id"]
    assert client.get(f"/api/group/groups/{gid}/tasks/99999").status_code == 404
    assert client.patch(f"/api/group/groups/{gid}/tasks/99999", json={"status": "done"}).status_code == 404


def test_task_broadcast(client):
    g = _g(client)
    gid = g["group"]["id"]
    from app import group_bus
    q = group_bus.subscribe(gid)
    try:
        t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "广播"}).json()["task"]
        seen = []
        for _ in range(3):
            try:
                seen.append(q.get(timeout=1))
            except Exception:
                break
        assert any(e.get("type") == "task" and e.get("task_id") == t["id"] for e in seen)
    finally:
        group_bus.unsubscribe(gid, q)


def test_prompt_text(client):
    g = _g(client)
    gid = g["group"]["id"]
    t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "核对孔位"}).json()["task"]
    r = client.get(f"/api/group/groups/{gid}/tasks/{t['id']}/prompt").json()
    assert r["text"].startswith("@") and "核对孔位" in r["text"]


def test_ui_has_task_card(client):
    html = client.get("/hud/group.html").text
    for token in ("taskBtn", "dlgTask", "tcard", "data-task", "paneTask", "taskbar"):
        assert token in html, token
