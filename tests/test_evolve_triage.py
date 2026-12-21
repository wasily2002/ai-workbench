"""R33：缺口分级（该问人还是该扩写）+ 扩写自检（像不像自己的技能）。

两个闸门都只用"字面 + 词表偏置"，所以用例不需要模型：跑得快、结果确定。
判错的代价不对称——宁可留一条 open 缺口等人一句话，也别拿模型的想象力给错技能扩量。
"""

import pytest

from app import ai_local, evolve


@pytest.fixture(autouse=True)
def _seed(client):
    evolve.seed_bank()
    evolve.rebuild_routes()


def test_triage_marks_ask_when_nothing_similar(client):
    """库里完全没有同类说法：不许硬猜，标成 ask 并给问句。"""
    r = evolve.triage_text("给火星轨道上的探测器补个燃料罐")
    assert r["triage"] == "ask"
    assert r["tool"] is None
    assert r["question"] and "这句" in r["question"]


def test_triage_keeps_guess_when_it_has_support(client):
    """副驾当时想选的技能在库里确实有同类说法：直接扩写，别打扰人。"""
    r = evolve.triage_text("这栋楼一共几层几间", "room.list")
    assert r["triage"] == "tool" and r["tool"] == "room.list"
    assert r["question"] is None


def test_triage_falls_back_to_top_tool(client):
    r = evolve.triage_text("带我走到会议室去", None)
    assert r["triage"] == "tool" and r["tool"] == "room.route"


def test_hint_bonus_beats_lexical_noise(client):
    """`这栋楼有多少层` 曾被 `我手上现在有多少文件多少世界` 抢走（"有多少"），词表要把它拽回来。"""
    sc = evolve._tool_scores("这栋楼有多少层")
    assert sc[0]["tool"] == "room.list"
    assert evolve._hint_bonus("这栋楼有多少层", "room.list") >= 0.3


def test_lex_ignores_numbers(client):
    """坐标不是语义：`握紧那个零件 0.6 …` 不能因为"都是数字"就像 `发个瓦片任务 100 200`。"""
    a = "握紧那个零件 0.6 0.2 0.02 0.25 0.3 0.05"
    assert evolve._lex(a, "发个瓦片任务 100 200") < 0.2
    assert evolve._lex(a, "把零件抓起来") > 0.1


def test_record_miss_stores_triage_and_question(client):
    gid = evolve.record_miss("给火星轨道上的探测器补个燃料罐", None, source="test")
    g = [x for x in evolve.gaps() if x["id"] == gid][0]
    assert g["triage"] == "ask" and g["question"]


def test_assign_gap_pins_tool_and_clears_question(client):
    gid = evolve.record_miss("给火星轨道上的探测器补个燃料罐", None, source="test")
    r = evolve.assign_gap(gid, "world.list")
    assert r["ok"] and r["tool"] == "world.list"
    g = [x for x in evolve.gaps() if x["id"] == gid][0]
    assert g["triage"] == "tool" and g["guess_tool"] == "world.list" and not g["question"]


def test_selfcheck_keeps_same_tool_and_drops_cross_tool(client):
    """真实扩写产物该留下；把 arm 的说法挂到 files.search 上该被丢掉，并说明更像谁。"""
    good = evolve.selfcheck(["帮我再找找提到合同的", "把那份合同搜出来"], "files.search")
    assert [x["text"] for x in good["kept"]] == ["帮我再找找提到合同的", "把那份合同搜出来"]

    bad = evolve.selfcheck(["握紧那个零件 0.6 0.2 0.02 0.25 0.3 0.05"], "files.search")
    assert not bad["ok"] and bad["dropped"][0]["best"] == "arm.pick"


def test_selfcheck_does_not_score_a_route_against_itself(client):
    """原句就是库里那条短语时不能自己给自己打分（否则永远 1.0），只剩词表偏置。"""
    r = evolve.selfcheck(["把零件抓起来"], "arm.pick")
    assert r["ok"] and r["kept"][0]["score"] < 0.6


def test_expand_gap_drops_what_selfcheck_rejects(client, monkeypatch):
    gid = evolve.record_miss("给火星轨道上的探测器补个燃料罐", "world.list", source="test")
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("把零件抓起来", {"ok": True, "elapsed_ms": 5}))
    r = evolve.expand_gap(gid, None, 3, apply=True)
    assert r["ok"] is False and r["error"] == "selfcheck_rejected"
    assert r["dropped"], "被丢的说法要带理由回前端"
    g = [x for x in evolve.gaps() if x["id"] == gid][0]
    assert g["status"] == "open" and g["triage"] == "ask", "自检全灭就退回问人"


def test_expand_gap_reports_kept_and_dropped(client, monkeypatch):
    gid = evolve.record_miss("这份报价单在哪 我想看看", "files.search", source="test")
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("帮我找下报价单\n把零件抓起来", {"ok": True, "elapsed_ms": 5}))
    r = evolve.expand_gap(gid, None, 3, apply=True)
    assert r["ok"] is True and r["added"] >= 1
    assert [x["text"] for x in r["kept"]][0] == "帮我找下报价单"
    assert r["dropped"] and r["dropped"][0]["best"] == "arm.pick"


def test_triage_and_assign_endpoints(client):
    gid = client.post("/api/evolve/miss",
                      json={"text": "给火星轨道上的探测器补个燃料罐"}).json()["gap_id"]
    t = client.get(f"/api/evolve/gaps/{gid}/triage").json()
    assert t["triage"] == "ask" and t["question"]
    a = client.post(f"/api/evolve/gaps/{gid}/assign", json={"tool": "world.list"}).json()
    assert a["ok"] and a["tool"] == "world.list"
    assert client.get("/api/evolve/gaps/999999/triage").status_code == 404
