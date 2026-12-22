"""R60：群消息搜索 + 待办我。

做的判断：群里问过的事、发过的文件，滚两屏就找不到了；「我欠谁什么」靠脑子记。
搜索给的是「点一下就跳到那句话」，待办我给的是「我负责的任务 + 点了我的名还没看」。
这里验五件事——命中/转义/过滤/越界历史/聚合口径。
"""

from __future__ import annotations


def _g(client, name="搜索群"):
    return client.post("/api/group/groups", json={"name": name}).json()


def _human(g):
    return next(m for m in g["members"] if m["kind"] == "human")


def _say(client, gid, text, as_member=None):
    body = {"text": text}
    if as_member:
        body["as_member"] = as_member
    return client.post(f"/api/group/groups/{gid}/messages", json=body).json()


def _search(client, **kw):
    qs = "&".join(f"{k}={v}" for k, v in kw.items() if v is not None)
    return client.get(f"/api/group/search?{qs}").json()


def test_search_hits_and_snippet(client):
    g = _g(client)
    gid = g["group"]["id"]
    _say(client, gid, "3 号图纸的孔位公差按 ±0.05 走")
    _say(client, gid, "报价单明天给客户")
    d = _search(client, q="孔位")
    assert d["total"] == 1
    hit = d["hits"][0]
    assert "孔位" in hit["text"] and hit["group_id"] == gid
    assert hit["group_name"] == "搜索群" and hit["member_name"] == "我"


def test_search_two_char_chinese_works(client):
    """两字中文词是群聊里最常见的查询，LIKE 路径必须能命中（FTS 的 trigram 做不到）。"""
    g = _g(client)
    gid = g["group"]["id"]
    _say(client, gid, "夹具松了")
    assert _search(client, q="夹具")["total"] == 1


def test_search_escapes_wildcards(client):
    g = _g(client)
    gid = g["group"]["id"]
    _say(client, gid, "毛利率 45% 左右")
    _say(client, gid, "毛利率 45 左右")
    assert _search(client, q="45%")["total"] == 1, "% 要当字面量，不能当通配符"
    assert _search(client, q="%")["total"] == 1


def test_search_filters_by_group_and_member(client):
    a = _g(client, "甲群")
    b = _g(client, "乙群")
    _say(client, a["group"]["id"], "共同话题 报价")
    _say(client, b["group"]["id"], "共同话题 报价")
    assert _search(client, q="共同话题")["total"] == 2
    assert _search(client, q="共同话题", gid=a["group"]["id"])["total"] == 1
    ai = next(m for m in a["members"] if m["kind"] == "ai")
    _say(client, a["group"]["id"], "@AI 助手 报价在这里", as_member=ai["id"])
    assert _search(client, q="报价在这里", mid=ai["id"])["total"] == 1
    assert _search(client, q="报价在这里", mid=_human(a)["id"])["total"] == 0


def test_search_excludes_revoked(client):
    g = _g(client)
    gid = g["group"]["id"]
    m = _say(client, gid, "这条要撤回的关键字")
    assert _search(client, q="要撤回")["total"] == 1
    client.post(f"/api/group/groups/{gid}/messages/{m['message']['id']}/revoke", json={})
    assert _search(client, q="要撤回")["total"] == 0


def test_search_empty_q_returns_recent(client):
    g = _g(client)
    gid = g["group"]["id"]
    for i in range(3):
        _say(client, gid, f"第 {i} 条")
    d = _search(client, gid=gid)
    assert len(d["hits"]) == 3 and d["hits"][0]["text"].endswith("第 2 条"), "最新的排最前"


def test_search_by_task_evidence(client):
    g = _g(client)
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "核对孔位"}).json()
    tid = r["task"]["id"]
    d = _search(client, q="核对孔位", task_id=tid)
    assert d["total"] >= 1 and d["hits"][0]["task_id"] == tid


def test_group_detail_around_returns_window(client):
    """搜索点进一条很老的消息：要能只载入它附近那一段。"""
    g = _g(client)
    gid = g["group"]["id"]
    from app.db import get_conn
    with get_conn() as conn:
        ids = []
        for i in range(400):
            cur = conn.execute(
                "INSERT INTO group_messages(group_id, member_id, role, content) VALUES (?,?,?,?)",
                (gid, _human(g)["id"], "human", f"m{i}")).lastrowid
            ids.append(cur)
        conn.commit()
    mid = ids[200]
    d = client.get(f"/api/group/groups/{gid}?around={mid}").json()
    got = [m["id"] for m in d["messages"]]
    assert mid in got and ids[0] not in got and ids[-1] not in got
    assert got == sorted(got) and len(got) == 301   # 前 120 + 自己 + 后 180


def test_group_detail_defaults_to_latest_300(client):
    """以前取的是「最早 300 条」，群聊一长新消息就刷不出来，这里钉住。"""
    g = _g(client)
    gid = g["group"]["id"]
    for i in range(310):
        _say(client, gid, f"n{i}")
    d = client.get(f"/api/group/groups/{gid}").json()
    msgs = d["messages"]
    assert len(msgs) == 300
    assert msgs[-1]["content"] == "n309" and msgs[0]["content"] == "n10"


def test_inbox_lists_my_tasks_only(client):
    g = _g(client)
    gid = g["group"]["id"]
    me = _human(g)["id"]
    t1 = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "我接的"}).json()["task"]
    client.post(f"/api/group/groups/{gid}/tasks/{t1['id']}/claim", json={"as_member": me})
    t2 = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "别人的", "as_member": me}).json()["task"]
    ai = next(m for m in g["members"] if m["kind"] == "ai")
    client.post(f"/api/group/groups/{gid}/tasks/{t2['id']}/claim", json={"as_member": ai["id"]})
    d = client.get("/api/group/inbox").json()
    titles = [t["title"] for t in d["tasks"]]
    assert "我接的" in titles and "别人的" not in titles
    assert all("group_name" in t for t in d["tasks"])


def test_inbox_unassigned_counts_and_done_drops(client):
    g = _g(client)
    gid = g["group"]["id"]
    t = client.post(f"/api/group/groups/{gid}/tasks", json={"title": "没人接的活"}).json()["task"]
    d = client.get("/api/group/inbox").json()
    row = next(x for x in d["tasks"] if x["id"] == t["id"])
    assert row["mine_kind"] == "unassigned", "我建的、没人接的，也算我欠着"
    client.patch(f"/api/group/groups/{gid}/tasks/{t['id']}", json={"status": "done"})
    d2 = client.get("/api/group/inbox").json()
    assert all(x["id"] != t["id"] for x in d2["tasks"])


def test_inbox_mentions_flag_and_unread_count(client):
    g = _g(client)
    gid = g["group"]["id"]
    ai = next(m for m in g["members"] if m["kind"] == "ai")
    _say(client, gid, "@我 看一下这个报价", as_member=ai["id"])
    d = client.get("/api/group/inbox").json()
    row = next(m for m in d["mentions"] if "@我" in m["text"])
    assert row["unread"] is True and d["unread"] >= 1
    assert d["count"] == len(d["tasks"]) + d["unread"]
    # 读过之后：消息还留在列表里方便回看，但不再算「欠着」
    client.post(f"/api/group/groups/{gid}/read", json={})
    d2 = client.get("/api/group/inbox").json()
    row2 = next(m for m in d2["mentions"] if "@我" in m["text"])
    assert row2["unread"] is False
    assert d2["unread"] == 0
    assert all(m["unread"] is False for m in d2["mentions"])


def test_inbox_ignores_my_own_mention(client):
    g = _g(client)
    gid = g["group"]["id"]
    _say(client, gid, "@我 自己点自己不算")
    d = client.get("/api/group/inbox").json()
    assert all("自己点自己" not in m["text"] for m in d["mentions"])


def test_ui_tokens_present(client):
    html = client.get("/hud/group.html").text
    for token in ('id="q"', 'id="sq"', 'id="sPanel"', 'id="inboxBtn"', 'id="inboxPanel"',
                  'id="histBar"', 'function doSearch', 'function loadInbox', 'function jumpTo'):
        assert token in html, token
