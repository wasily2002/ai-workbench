"""R32：参数型技能的槽位化扩写。

核心命题：**扩"说法"不扩"数字"**。句子里的坐标/路径先抠成 `@`，模型只改说法，
填回去时顺手把参数塞进路由——这样扩出来的路由既能命中，也能直接执行。
"""

from app import ai_local, evolve
import pytest


@pytest.fixture
def seeded_routes():
    """R62.1：扩写要过自检，自检是"拿库里的同类证据"比出来的。同模块里前一个用例刚灌进
    去的说法会让后一个用例被判成"更像别的技能"，而库被清空时又会因"没有同类证据"全被拒。
    所以这两个用例各自先把「本技能的两条真样本」铺好，再删掉可能冲突的旧路由。"""
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("DELETE FROM learned_routes")
        conn.execute("DELETE FROM evolve_gaps")
        conn.commit()
    evolve.capture("把桌上那个方块搬一下 0.1 0.2 0.3 0.4 0.5 0.6", "arm.pick",
                   {"start": [0.1, 0.2, 0.3], "goal": [0.4, 0.5, 0.6]}, ok=True)
    evolve.capture("经纬 22.5 114.0 是哪儿", "world.locate", {"lat": 22.5, "lon": 114.0}, ok=True)
    evolve.rebuild_routes()
    yield


def test_slotify_four_param_tools():
    a = evolve.slotify("把桌上那块东西挪到右边 0.35 0 0.02 0.15 0.25 0.02", "arm.pick")
    assert a["template"] == "把桌上那块东西挪到右边 @"
    assert a["args"] == {"start": [0.35, 0.0, 0.02], "goal": [0.15, 0.25, 0.02]}

    b = evolve.slotify("惠州在星球上哪个点 22.5431 114.0579", "world.locate")
    assert b["args"] == {"lat": 22.5431, "lon": 114.0579}

    c = evolve.slotify("把那块高程瓦片派出去 0 0", "compute.publish")
    assert c["args"] == {"cx": 0.0, "cz": 0.0}

    d = evolve.slotify("读文件 docs/MICRO.md", "file.read")
    assert d["args"] == {"path": "docs/MICRO.md"} and d["template"] == "读文件 @"


def test_slotify_returns_none_for_non_param_and_paramless():
    assert evolve.slotify("家底怎么样", "workspace.overview") is None, "非参数型技能不该有槽位"
    assert evolve.slotify("挪一下那块东西", "arm.pick") is None, "没有六个数字就不该硬拆"
    assert evolve.slotify("在哪个星球", "world.locate") is None


def test_locate_slot_requires_lat_range():
    """120 不可能是纬度，所以 120 114 不是一对经纬。"""
    assert evolve._slot_locate("随便 120 114") is None
    assert evolve._slot_locate("惠州 22.5 114.0")["args"] == {"lat": 22.5, "lon": 114.0}


def test_expand_slot_renders_back_and_keeps_args(client, monkeypatch):
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("查一下 @ 在哪\n@ 换算成坐标\n这两句没有占位符", {"ok": True, "elapsed_ms": 8}))
    r = evolve.expand_slot("惠州在星球上哪个点 22.5431 114.0579", "world.locate", 3)
    assert r["ok"] and r["slot"] is True
    assert r["texts"] == ["查一下 22.5431 114.0579 在哪", "22.5431 114.0579 换算成坐标"]
    assert all(c["args"] == {"lat": 22.5431, "lon": 114.0579} for c in r["calls"])
    assert "这两句没有占位符" not in str(r["texts"]), "没有 @ 的行必须被丢掉"


def test_expand_slot_merges_multiple_passes(client, monkeypatch):
    """1.5B 一次只写一行，所以按不同温度多打几轮再合并（最多 3 轮）。"""
    seen = []

    def fake(msgs, max_tokens=0, temperature=0):
        seen.append(temperature)
        n = len(seen)
        return (f"挪一下 @ 到右边\n第{n}轮", {"ok": True, "elapsed_ms": 5})

    monkeypatch.setattr(ai_local, "chat", fake)
    r = evolve.expand_slot("把东西挪 0.35 0 0.02 0.15 0.25 0.02", "arm.pick", 3)
    assert r["ok"] and r["passes"] == 3 and len(seen) == 3
    assert r["texts"] == ["挪一下 0.35 0 0.02 0.15 0.25 0.02 到右边"], "同一句话只留一条"


def test_repair_slot_puts_back_dropped_placeholder():
    """实测 1.5B 有一半概率把 @ 忘掉、或直接把原数字抄回来，都得救回来。"""
    info = evolve.slotify("夹住那个零件 0.5 0.1 0.1 0.3 0.3 0.1", "arm.pick")
    assert evolve._repair_slot("抓起那个零件", info) == "抓起那个零件 @"
    assert (evolve._repair_slot("拿起 0.5 0.1 0.1 0.3 0.3 0.1 那个零件", info)
            == "拿起 @ 那个零件")
    assert evolve._repair_slot("捏住 @ 挪出去", info) == "捏住 @ 挪出去"


def test_expand_gap_uses_slot_path_and_stores_args(client, monkeypatch, seeded_routes):
    gid = evolve.record_miss("桌上那个方块给我搬一下 0.1 0.2 0.3 0.4 0.5 0.6", "arm.pick", source="test")
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("把 @ 的方块搬走", {"ok": True, "elapsed_ms": 6}))
    r = evolve.expand_gap(gid, None, 3, apply=True)
    assert r["ok"] and r["slot"] is True and r["args"]["goal"] == [0.4, 0.5, 0.6]
    want = "把 0.1 0.2 0.3 0.4 0.5 0.6 的方块搬走"
    row = [x for x in evolve.routes() if x["text"] == want]
    assert row and row[0]["args"]["start"] == [0.1, 0.2, 0.3], "扩写出来的路由必须带参数"


def test_plain_fallback_still_carries_args(client, monkeypatch):
    """模型死活不写 @ 时退回纯文本，但参数必须沿用原句，否则这条路由没法执行。"""
    m = "桌上那个零件 0.2 0.1 0.1 0.4 0.4 0.1"
    gid = evolve.record_miss(m, "arm.pick", source="test")
    monkeypatch.setattr(evolve, "expand_slot", lambda *a, **k: {"ok": False, "texts": [], "calls": []})
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("捏住那个零件", {"ok": True, "elapsed_ms": 6}))
    r = evolve.expand_gap(gid, None, 3, apply=True)
    assert r["ok"] and r["slot"] is False and r["degraded"] is True
    assert r["args"]["goal"] == [0.4, 0.4, 0.1]
    row = [x for x in evolve.routes() if x["text"] == "捏住那个零件"]
    assert row and row[0]["args"]["start"] == [0.2, 0.1, 0.1]


def test_plan_returns_args_from_learned_route(client):
    evolve.capture("拽一下 0.7 0.1 0.1 0.2 0.2 0.2", "arm.pick",
                   {"start": [0.7, 0.1, 0.1], "goal": [0.2, 0.2, 0.2]}, ok=True)
    evolve.rebuild_routes()
    out = evolve.plan_evolved("拽一下 0.7 0.1 0.1 0.2 0.2 0.2")
    assert out["calls"][0]["tool"] == "arm.pick"
    assert out["calls"][0]["args"]["start"] == [0.7, 0.1, 0.1]


def test_expand_slot_endpoint_reports_slot_flag(client, monkeypatch, seeded_routes):
    gid = client.post("/api/evolve/miss",
                      json={"text": "经纬 31.2 121.5 是哪儿", "guess_tool": "world.locate"}).json()["gap_id"]
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("@ 落在哪\n帮我看看 @", {"ok": True, "elapsed_ms": 6}))
    r = client.post(f"/api/evolve/gaps/{gid}/expand", json={"n": 3}).json()
    assert r["slot"] is True and r["args"] == {"lat": 31.2, "lon": 121.5}
    assert r["added"] >= 1, "R33 起自检会截掉没有同类证据的说法，不强求满 2 条"
