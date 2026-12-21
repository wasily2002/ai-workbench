"""R34：分级回填（人点一下就把这句话变成真样本）+ 词表自动生长。

两个都是"把人的一次判断变成长期资产"：R33 的 assign 只记了个 guess_tool，
人判断过、句子对库没用，下次同一句还得再问；R33 的词表是我手写的 13 行，
治得了 `这栋楼有多少层`，治不了下一个我没预料到的说法。
"""

import pytest

from app import ai_local, evolve


@pytest.fixture(autouse=True)
def _seed(client):
    evolve.seed_bank()
    evolve.rebuild_routes()


def test_assign_backfills_the_sentence_as_a_real_sample(client):
    """人点「就是它」之后，这句话本身必须进库，并且下次直接命中。"""
    text = "这栋楼一共几层几间"
    gid = evolve.record_miss(text, None, source="test")
    before = evolve.plan_evolved(text)["calls"]
    r = evolve.assign_gap(gid, "room.list")
    assert r["ok"] and r["filled"] is True
    after = evolve.plan_evolved(text)
    assert after["calls"] and after["calls"][0]["tool"] == "room.list"
    assert not before, "回填前这句应当没人接"


def test_assign_keeps_slot_args(client):
    """参数型句子回填时也要带走坐标，否则这条路由执行不了。"""
    text = "捏住那个零件 0.6 0.2 0.02 0.25 0.3 0.05"
    gid = evolve.record_miss(text, None, source="test")
    r = evolve.assign_gap(gid, "arm.pick")
    assert r["filled"] and r["args"]["goal"] == [0.25, 0.3, 0.05]
    out = evolve.plan_evolved("捏住那个零件 0.6 0.2 0.02 0.25 0.3 0.05")
    assert out["calls"][0]["tool"] == "arm.pick"
    assert out["calls"][0]["args"]["start"] == [0.6, 0.2, 0.02]


def test_assign_can_skip_learning(client):
    text = "这栋楼总共几层楼"
    gid = evolve.record_miss(text, None, source="test")
    r = evolve.assign_gap(gid, "room.list", learn=False)
    assert r["ok"] and r["filled"] is False
    assert not [x for x in evolve.routes(500) if x["text"] == text], "learn=false 不该入库"


def test_learn_hints_finds_tool_specific_words(client):
    """词表从库里长：`楼`/`层` 只在 room.list 出现，才有资格当偏置。"""
    # 用一个别的技能绝不会说的词，避免和共用语（房间/楼/层）纠缠
    evolve.capture("这栋楼的桁架分几间屋子", "room.list", None, ok=True, source="test")
    evolve.rebuild_routes()
    r = evolve.learn_hints(min_n=1)
    assert r["ok"] and r["hints"] > 0
    got = {x["hint"] for x in evolve.hints("room.list")}
    assert "桁架" in got or "桁" in got
    assert r["by_tool"].get("room.list", 0) > 0, "按工具统计要能报出这个技能学到多少词"


def test_learn_hints_skips_words_shared_by_tools(client):
    """到处都有的词不能进词表，否则等于给所有技能一起加分。"""
    evolve.capture("搜一下那个文件", "files.search", None, ok=True, source="test")
    evolve.capture("读一下那个文件", "file.read", None, ok=True, source="test")
    evolve.rebuild_routes()
    evolve.learn_hints(min_n=1)
    for tool in ("files.search", "file.read"):
        got = {x["hint"] for x in evolve.hints(tool)}
        assert "文件" not in got, f"{tool} 不该把公共词`文件`当独有词"


def test_learned_hints_lift_triage(client):
    """学到词表之后，同族新说法应当从 ask 变成 tool（或至少分更高）。"""
    evolve.capture("这栋楼的二层有几个房间", "room.list", None, ok=True, source="test")
    evolve.rebuild_routes()
    base = evolve._tool_scores("三层那边还有屋子吗")
    base_top = base[0]["score"] if base else 0
    evolve.learn_hints(min_n=1)
    lifted = evolve._tool_scores("三层那边还有屋子吗")
    assert lifted and lifted[0]["score"] >= base_top
    assert lifted[0]["tool"] == "room.list"


def test_triage_eval_reports_right_wrong_ask(client):
    r = evolve.triage_eval()
    assert len(r["rows"]) == 20
    for k in ("dev", "test"):
        assert sum(r["splits"][k].values()) == 10
    assert sum(r["overall"].values()) == 20


def test_hints_and_triage_endpoints(client):
    assert client.post("/api/evolve/hints/learn?min_n=1").json()["ok"] is True
    h = client.get("/api/evolve/hints").json()
    assert "hints" in h and h["seeded"]["room.list"]
    e = client.get("/api/evolve/triage/eval").json()
    assert e["overall"]["right"] >= 0 and len(e["rows"]) == 20


def test_assign_endpoint_reports_filled(client):
    gid = client.post("/api/evolve/miss", json={"text": "这栋楼一共几层几间"}).json()["gap_id"]
    r = client.post(f"/api/evolve/gaps/{gid}/assign", json={"tool": "room.list"}).json()
    assert r["ok"] and r["filled"] is True
