"""R55：群里 @ 两个以上 AI 时并行回答，事件交错但每个成员各说各的。

排队的问题在真实使用里很扎眼：一个挂着 qwen-3b 的成员在慢慢吐字，另一个本来一句话就能答完的
也得干等。这里要证明三件事：① 两个成员真的同时在跑；② 事件交错后仍然每个成员一个气泡
（事件都带 member_id）；③ 关掉并行还能回到原来的串行行为。
"""

from __future__ import annotations

import threading
import time

import pytest

from app import ai_copilot, group_chat


def _ai_members(g):
    return [m for m in g["members"] if m["kind"] == "ai"]


def _add_ai(client, gid, name, preset="timekeeper"):
    r = client.post(f"/api/group/groups/{gid}/members", json={"name": name, "kind": "ai", "preset": preset}).json()
    return next(m for m in r["members"] if m["name"] == name)


def test_two_members_run_concurrently(client, monkeypatch):
    g = client.post("/api/group/groups", json={"name": "并行群"}).json()
    gid = g["group"]["id"]
    a = _ai_members(g)[0]
    b = _add_ai(client, gid, "时间管家")

    threads = set()

    def fake(sid, message, **kw):
        threads.add(threading.current_thread().name)
        yield {"type": "delta", "text": "x"}
        time.sleep(0.25)
        yield {"type": "done", "reply": {"content": "好", "meta": {}}}

    monkeypatch.setattr(ai_copilot, "respond_events", fake)
    t0 = time.time()
    events = list(group_chat.post_stream(gid, f"@{a['name']} @{b['name']} 现在几点"))
    spent = time.time() - t0

    assert spent < 0.45, f"两个成员应该同时在跑，实际用了 {spent:.2f}s"
    assert len(threads) >= 2, "每个成员各占一个工作线程"
    kinds = [e["type"] for e in events]
    assert kinds.count("start") == 2 and kinds.count("end") == 2
    assert kinds[-1] == "done"


def test_interleaved_events_stay_per_member(client, monkeypatch):
    g = client.post("/api/group/groups", json={"name": "交错群"}).json()
    gid = g["group"]["id"]
    a = _ai_members(g)[0]
    b = _add_ai(client, gid, "时间管家")
    slow, fast = (a["id"], b["id"]) if a["id"] < b["id"] else (b["id"], a["id"])

    def fake(sid, message, **kw):
        # R94：两个成员回**同一句**会被同轮去重（群里不需要同一句话贴两遍），
        # 这条测的是「交错 + 事件归属」，所以让两人各说各的内容。
        # 判据用提示里的「名字是「X」」——群上下文里也会出现别人的名字，不能用裸子串。
        first = "名字是「AI 助手」" in message
        mine = "abc" if first else "xyz"
        delay = 0.30          # 两人同样慢，才有「事件交错」可看
        for ch in mine:
            time.sleep(delay / 3)
            yield {"type": "delta", "text": ch}
        yield {"type": "done", "reply": {"content": mine, "meta": {}}}

    monkeypatch.setattr(ai_copilot, "respond_events", fake)
    events = list(group_chat.post_stream(gid, f"@{a['name']} @{b['name']} 在吗"))

    deltas = [e for e in events if e["type"] == "delta"]
    assert len(deltas) == 6
    # 交错：两个 member_id 交替出现，而不是一个人三条连在一起
    seq = [e["member_id"] for e in deltas]
    switches = sum(1 for i in range(1, len(seq)) if seq[i] != seq[i - 1])
    assert switches >= 2, f"应该有交错，实际顺序 {seq}"

    msgs = [e for e in events if e["type"] == "msg"]
    assert {m["member_id"] for m in msgs} == {slow, fast}
    assert sorted(m["content"] for m in msgs) == ["abc", "xyz"]


def test_parallel_off_keeps_serial_order(client, monkeypatch):
    g = client.post("/api/group/groups", json={"name": "串行群"}).json()
    gid = g["group"]["id"]
    a = _ai_members(g)[0]
    b = _add_ai(client, gid, "时间管家")

    def fake(sid, message, **kw):
        yield {"type": "delta", "text": "x"}
        yield {"type": "done", "reply": {"content": "好", "meta": {}}}

    monkeypatch.setattr(ai_copilot, "respond_events", fake)
    events = list(group_chat.post_stream(gid, f"@{a['name']} @{b['name']} 在吗", parallel=False))
    kinds = [e["type"] for e in events]
    assert kinds[:3] == ["human", "start", "start"]
    # 串行：先 end 掉第一个，才会出现第一个成员的 msg→第二个 delta
    first_end = kinds.index("end")
    assert all(e["type"] != "msg" or e["member_id"] == a["id"]
               for e in events[:first_end])
    assert kinds[-1] == "done"

