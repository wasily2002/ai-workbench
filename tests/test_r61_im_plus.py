"""R61：三端自适应的 IM 补强 —— AI 成员设置、语音/视频消息、群二维码、长对话摘要。

这里只钉「能不能用、口径对不对」：
设置改得进去且非法值会拒；人设与纪要真的进了提示词；语音/视频按类型落库；
二维码带口令；摘要滚动不重复压。
"""

from __future__ import annotations

import inspect

from app import group_chat, group_summary
from app.db import get_conn


def _g(client, name="R61 群"):
    return client.post("/api/group/groups", json={"name": name}).json()


def _ai(g):
    return next(m for m in g["members"] if m["kind"] == "ai")


def _human(g):
    return next(m for m in g["members"] if m["kind"] == "human")


def _say(client, gid, text, as_member=None, kind="text"):
    body = {"text": text, "kind": kind}
    if as_member:
        body["as_member"] = as_member
    return client.post(f"/api/group/groups/{gid}/messages", json=body).json()


def test_profile_defaults(client):
    g = _g(client)
    gid, ai = g["group"]["id"], _ai(g)["id"]
    d = client.get(f"/api/group/groups/{gid}/members/{ai}/profile").json()
    m = d["member"]
    assert m["temperature"] == 0.3 and m["max_tokens"] == 160
    assert "skills" in d and isinstance(d["skills"], list), "要给技能清单，面板才有得勾"


def test_profile_update_all_fields(client):
    g = _g(client)
    gid, ai = g["group"]["id"], _ai(g)["id"]
    r = client.patch(f"/api/group/groups/{gid}/members/{ai}/profile",
                     json={"name": "图纸小哥", "role": "只看图纸和尺寸", "persona": "话短、先给数",
                           "temperature": 0.7, "max_tokens": 320, "skills": ["file.find", "file.read"]})
    assert r.status_code == 200
    m = r.json()["member"]
    assert m["name"] == "图纸小哥" and m["role"] == "只看图纸和尺寸"
    assert m["persona"] == "话短、先给数"
    assert abs(m["temperature"] - 0.7) < 1e-6 and m["max_tokens"] == 320
    assert m["skills"] == ["file.find", "file.read"]


def test_profile_rejects_bad_values(client):
    g = _g(client)
    gid, ai = g["group"]["id"], _ai(g)["id"]
    base = f"/api/group/groups/{gid}/members/{ai}/profile"
    assert client.patch(base, json={"temperature": 3}).status_code == 400
    assert client.patch(base, json={"max_tokens": 4}).status_code == 400
    assert client.patch(base, json={}).status_code == 400
    assert client.patch(base, json={"name": "  "}).status_code == 400
    hu = _human(g)["id"]
    assert client.patch(f"/api/group/groups/{gid}/members/{hu}/profile",
                        json={"name": "x"}).status_code == 404, "人不是 AI，没有这些设置"


def test_persona_goes_into_prompt(client):
    g = _g(client)
    gid, ai = g["group"]["id"], _ai(g)["id"]
    client.patch(f"/api/group/groups/{gid}/members/{ai}/profile",
                 json={"role": "只核孔位", "persona": "说话像车间师傅"})
    mem = next(m for m in client.get(f"/api/group/groups/{gid}/members").json()["members"]
               if m["id"] == ai) if False else group_chat.members(gid)[1]
    mem = next(m for m in group_chat.members(gid) if m["id"] == ai)
    p = group_chat._prompt(mem, "孔位对吗", [{"role": "human", "content": "3 号图纸"}], gid)
    assert "只核孔位" in p and "说话像车间师傅" in p


def test_summary_build_and_no_repeat(client):
    g = _g(client)
    gid, me = g["group"]["id"], _human(g)["id"]
    for i in range(45):
        _say(client, gid, f"第 {i} 条：孔位公差要复核", me)
    r = group_summary.build(gid, use_model=False)
    assert r["ok"] and r["count"] >= 40
    s = r["summary"]
    assert s["source"] == "extract" and 0 < len(s["text"]) <= 400
    assert s["upto_msg_id"] == max(m["id"] for m in client.get(f"/api/group/groups/{gid}").json()["messages"])
    again = group_summary.build(gid, use_model=False)
    assert again["ok"] is False and again["reason"] == "nothing_new", "同一段不许压两遍"


def test_summary_threshold_maybe(client):
    g = _g(client)
    gid = g["group"]["id"]
    for i in range(10):
        _say(client, gid, f"短聊 {i}")
    assert group_summary.maybe(gid, use_model=False)["ok"] is False
    for i in range(35):
        _say(client, gid, f"补 {i}")
    got = group_summary.maybe(gid, use_model=False)
    assert got["ok"] is True


def test_summary_injected_into_context(client):
    g = _g(client)
    gid, ai = g["group"]["id"], _ai(g)["id"]
    for i in range(42):
        _say(client, gid, f"唠 {i} 关于报价单的事")
    group_summary.build(gid, use_model=False)
    mem = next(m for m in group_chat.members(gid) if m["id"] == ai)
    p = group_chat._prompt(mem, "接着说说", [], gid)
    assert "更早的群聊纪要" in p and "报价单" in p


def test_summary_api(client):
    g = _g(client)
    gid = g["group"]["id"]
    assert client.get(f"/api/group/groups/{gid}/summary").json()["summary"] is None
    for i in range(42):
        _say(client, gid, f"API 唠 {i}")
    r = client.post(f"/api/group/groups/{gid}/summarize", json={"use_model": False}).json()
    assert r["ok"]
    got = client.get(f"/api/group/groups/{gid}/summary").json()["summary"]
    assert got and got["text"]


def test_voice_and_video_upload(client):
    g = _g(client)
    gid = g["group"]["id"]
    r = client.post(f"/api/group/groups/{gid}/upload?kind=voice",
                    files={"file": ("v.webm", b"OggS" + b"0" * 4096, "audio/webm")})
    assert r.status_code == 200 and r.json()["kind"] == "voice"
    assert r.json()["media"]["kind"] == "voice"
    r2 = client.post(f"/api/group/groups/{gid}/upload?kind=video",
                     files={"file": ("a.webm", b"\x00" * 4096, "video/webm")})
    assert r2.json()["kind"] == "video", "同为 .webm：说的视频就得按视频算"
    r3 = client.post(f"/api/group/groups/{gid}/upload",
                     files={"file": ("x.mp3", b"ID3" + b"0" * 2048, "audio/mpeg")})
    assert r3.json()["kind"] == "voice", "没给 hint 时按后缀猜"


def test_voice_message_roundtrip(client):
    g = _g(client)
    gid, me = g["group"]["id"], _human(g)["id"]
    up = client.post(f"/api/group/groups/{gid}/upload?kind=voice",
                     files={"file": ("v.webm", b"OggS" + b"1" * 4096, "audio/webm")}).json()
    media = dict(up["media"], dur=3)
    r = _say(client, gid, "", as_member=me, kind="voice")
    assert r["message"]["id"], "空文本的语音消息也要能发出去"
    client.post(f"/api/group/groups/{gid}/messages",
                json={"text": "", "kind": "voice", "media": media, "as_member": me})
    detail = client.get(f"/api/group/groups/{gid}").json()
    v = [m for m in detail["messages"] if m["kind"] == "voice" and m["media"]]
    assert v and v[0]["media"]["url"].startswith("/api/group/groups/")
    assert v[0]["media"]["dur"] == 3


def test_qrcode_with_join_code(client):
    g = _g(client)
    gid = g["group"]["id"]
    client.patch(f"/api/group/groups/{gid}/join-code", json={"code": "3721"})
    d = client.get(f"/api/group/groups/{gid}/qrcode?base=http://x.test").json()
    assert d["join_code"] == "3721"
    assert d["target"] == "http://x.test/hud/group.html?join=3721"
    assert "<svg" in d["svg"]


def test_respond_events_accepts_temperature():
    from app import ai_copilot
    sig = inspect.signature(ai_copilot.respond_events)
    assert "temperature" in sig.parameters and "max_tokens" in sig.parameters


def test_ui_tokens_present(client):
    html = client.get("/hud/group.html").text
    for token in ('id="dlgProfile"', 'id="pfTemp"', 'id="pfSkills"', 'id="dlgQR"',
                  'id="pickVoice"', 'id="fVideo"', 'id="recBar"',
                  'class="voice"', 'class="vid"',
                  '@media (min-width:901px) and (max-width:1180px)',
                  '@media (max-width:560px)'):
        assert token in html, token
