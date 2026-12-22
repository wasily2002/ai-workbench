"""R56：把群聊补到 IM 的基线（群管理 / 图片文件 / 实时 / 面对面建群）。

参那篇「假如你来设计微信群聊」：群要有资料和公告、成员要有身份、消息要有类型、
新消息要能自己到别人屏幕上、拉人还有一个当面就能用的入口。AI 成员仍然是「角色 + 技能」，
只是现在它跟人一样占一个成员位、能看见图片（当附件名）和被点名。
"""

from __future__ import annotations

import io
import json
import time

import pytest

from PIL import Image

from app import group_bus, group_chat, group_media


def _group(client, name="IM 群"):
    return client.post("/api/group/groups", json={"name": name}).json()


def _png(size=(64, 48), color=(47, 107, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def test_group_profile_notice_and_owner(client):
    g = _group(client)
    gid = g["group"]["id"]
    me = next(m for m in g["members"] if m["kind"] == "human")
    assert me["rank"] == "owner", "建群的人就是群主"
    assert g["group"]["owner_mid"] == me["id"]

    r = client.patch(f"/api/group/groups/{gid}",
                     json={"name": "报价群", "notice": "报价单先 @报价助手"}).json()
    assert r["group"]["name"] == "报价群"
    assert r["group"]["notice"] == "报价单先 @报价助手"

    # 群名不许空
    assert client.patch(f"/api/group/groups/{gid}", json={"name": "  "}).status_code == 400
    # 什么都不传 = 400，而不是悄悄成功
    assert client.patch(f"/api/group/groups/{gid}", json={}).status_code == 400


def test_admin_rank_and_owner_locked(client):
    g = _group(client, "权限群")
    gid = g["group"]["id"]
    me = next(m for m in g["members"] if m["kind"] == "human")
    other = client.post(f"/api/group/groups/{gid}/members", json={"name": "老王", "kind": "human"}).json()
    other_id = next(m for m in other["members"] if m["name"] == "老王")["id"]

    r = client.patch(f"/api/group/groups/{gid}/members/{other_id}/rank", json={"rank": "admin"}).json()
    assert next(m for m in r["members"] if m["id"] == other_id)["rank"] == "admin"
    r = client.patch(f"/api/group/groups/{gid}/members/{other_id}/rank", json={"rank": "member"}).json()
    assert next(m for m in r["members"] if m["id"] == other_id)["rank"] == "member"

    assert client.patch(f"/api/group/groups/{gid}/members/{me['id']}/rank",
                        json={"rank": "admin"}).status_code == 409
    assert client.patch(f"/api/group/groups/{gid}/members/{other_id}/rank",
                        json={"rank": "god"}).status_code == 400


def test_image_message_has_thumb_and_can_be_fetched(client):
    g = _group(client, "图片群")
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/upload",
                    files={"file": ("图纸截图.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["kind"] == "image"
    m = d["media"]
    assert m["w"] == 64 and m["h"] == 48 and m["thumb_url"] and m["url"].startswith("/api/group")

    # 图片不 @ 也发得出去，而且不会有人抢答
    client.post(f"/api/group/groups/{gid}/messages", json={"text": "这版图纸", "kind": "image", "media": m})
    detail = client.get(f"/api/group/groups/{gid}").json()
    last = detail["messages"][-1]
    assert last["kind"] == "image" and last["media"]["name"] == "图纸截图.png"

    assert client.get(m["url"]).status_code == 200
    assert client.get(m["thumb_url"]).status_code == 200
    # 路径穿越不许穿出去
    assert client.get(f"/api/group/groups/{gid}/media/..%2F..%2Fmetadata.db").status_code == 404


def test_file_message_kind_and_size(client):
    g = _group(client, "文件群")
    gid = g["group"]["id"]
    data = b"col1,col2\n1,2\n" * 100
    r = client.post(f"/api/group/groups/{gid}/upload",
                    files={"file": ("bom.csv", data, "text/csv")}).json()
    assert r["kind"] == "file" and r["media"]["size"] == len(data)
    assert client.get(r["media"]["url"]).status_code == 200


def test_empty_upload_rejected(client):
    g = _group(client, "空文件群")
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/upload", files={"file": ("x.txt", b"", "text/plain")})
    assert r.status_code == 400


def test_new_message_is_broadcast_to_subscribers(client):
    g = _group(client, "广播群")
    gid = g["group"]["id"]
    q = group_bus.subscribe(gid)
    try:
        client.post(f"/api/group/groups/{gid}/messages", json={"text": "第二条人也看得见"})
        ev = q.get(timeout=3)
        assert ev["type"] == "message" and ev["message"]["content"] == "第二条人也看得见"
    finally:
        group_bus.unsubscribe(gid, q)


def test_group_settings_broadcast(client):
    g = _group(client, "改群名")
    gid = g["group"]["id"]
    q = group_bus.subscribe(gid)
    try:
        client.patch(f"/api/group/groups/{gid}", json={"notice": "新公告"})
        ev = q.get(timeout=3)
        assert ev["type"] == "group_updated"
    finally:
        group_bus.unsubscribe(gid, q)


def test_face_to_face_same_code_same_group(client):
    a = client.post("/api/group/groups/join", json={"code": "3721", "name": "小周"}).json()
    b = client.post("/api/group/groups/join", json={"code": "3721", "name": "小李"}).json()
    assert a["group"]["id"] == b["group"]["id"], "同一个数字进同一个群"
    names = [m["name"] for m in b["members"]]
    assert "小周" in names and "小李" in names
    # 群主是第一个用这个口令建群的人
    owner = next(m for m in b["members"] if m["rank"] == "owner")
    assert owner["name"] == "小周"
    # 位数不对直接拒
    assert client.post("/api/group/groups/join", json={"code": "12"}).status_code == 400


def test_join_code_set_and_clear(client):
    g = _group(client, "口令群")
    gid = g["group"]["id"]
    assert client.patch(f"/api/group/groups/{gid}/join-code", json={"code": "8899"}).json()["join_code"] == "8899"
    r = client.post("/api/group/groups/join", json={"code": "8899"}).json()
    assert r["group"]["id"] == gid
    assert client.patch(f"/api/group/groups/{gid}/join-code", json={"code": ""}).json()["join_code"] is None
    # 清掉之后同样的数字就是新群了
    r2 = client.post("/api/group/groups/join", json={"code": "8899"}).json()
    assert r2["group"]["id"] != gid


def test_events_endpoint_streams_hello(client):
    g = _group(client, "订阅群")
    gid = g["group"]["id"]
    with client.stream("GET", f"/api/group/groups/{gid}/events") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        first = next(r.iter_text())
    assert '"hello"' in first


def test_ui_has_im_bits():
    html = open("hud/group.html", encoding="utf-8").read()
    for bit in ("pickImg", "pickFile", "fImg", "tabSet", "setNotice", "joinFace",
                "faceCode", "/events", "data-rank", "class=\"pic\""):
        assert bit in html, f"群聊页面缺 {bit}"


def test_media_path_traversal_blocked(client):
    assert group_media.resolve(1, "../../metadata.db") is None
    assert group_media.resolve(1, "..") is None
