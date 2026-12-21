"""R31：缺口清单 —— 没听懂的话要留下来，由本机模型扩写补进路由库。

验收协议本身也在这里：**只拿 dev 的错句去扩写，test 不许碰**。
所以下面的用例既测管道，也测"扩写不会把没教过的 test 拉坏"这条纪律。
"""

import json

from app import ai_local, evolve


def test_clean_lines_drops_answer_style_lines():
    """1.5B 经常不写说法、直接回答用户——这种行必须挡掉，否则会污染路由库。"""
    raw = ("供应商的报价单在哪？找来找去都找不到。\n"
           "帮我找供应商报价\n"
           "这单我记下了，马上给您查。\n"
           "报价单文件呢")
    out = evolve._clean_lines(raw, "供应商的报价单在哪", 3)
    assert out == ["帮我找供应商报价", "报价单文件呢"], out


def test_expand_retries_once_when_first_pass_is_unusable(client, monkeypatch):
    calls = {"n": 0}

    def fake(msgs, max_tokens=0, temperature=0):
        calls["n"] += 1
        if calls["n"] == 1:
            return ("抱歉，我查不到。", {"ok": True, "elapsed_ms": 7})
        return ("帮我找报价单\n报价单放哪了", {"ok": True, "elapsed_ms": 9})

    monkeypatch.setattr(ai_local, "chat", fake)
    r = evolve.expand("报价单在哪", "files.search", 3)
    assert r["ok"] and r["tries"] == 2 and r["texts"] == ["帮我找报价单", "报价单放哪了"]


def test_miss_is_recorded_once_and_counted(client):
    g1 = evolve.record_miss("这句谁也听不懂", source="chat")
    g2 = evolve.record_miss("这句谁也听不懂！", source="chat")     # 标点不同 → 同一个键
    assert g1 == g2 > 0, "同一句话只留一条缺口，重复撞见累计次数"
    row = [g for g in evolve.gaps() if g["id"] == g1][0]
    assert row["n"] == 2 and row["status"] == "open"
    assert evolve.stats()["gaps_open"] >= 1


def test_clean_lines_rejects_numbering_dupes_and_long_lines():
    raw = "1. 我去二楼那间\n2、我去二楼那间。\n- 我想上楼\n这是一条特别特别特别长根本不可能是一句口语句子的东西\n  \n我要去二楼"
    out = evolve._clean_lines(raw, "我想去二楼那间", 3)
    # 编号/项目符号被剥掉；跟原句一字不差的重复被丢掉；超长行被丢掉；剩下三条按原顺序保留
    assert out == ["我去二楼那间", "我想上楼", "我要去二楼"], out


def test_expand_gap_feeds_routes_and_closes_gap(client, monkeypatch):
    gid = evolve.record_miss("活儿还没人接吗", "compute.board", source="test")
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("这些活儿谁干\n任务还挂着吗\n有人接单没有", {"ok": True, "elapsed_ms": 12}))
    r = evolve.expand_gap(gid, None, 3, apply=True)
    assert r["ok"] and r["tool"] == "compute.board" and len(r["texts"]) == 3
    routes = {x["text"] for x in evolve.routes()}
    assert "这些活儿谁干" in routes, "扩写出来的说法要真的进路由库"
    assert all(g["id"] != gid for g in evolve.gaps()), "处理过的缺口要从 open 里消失"
    with evolve.get_conn() as conn:
        src = conn.execute("SELECT DISTINCT source FROM evolve_samples WHERE text='这些活儿谁干'").fetchone()
    assert src["source"] == "expand", "扩写样本要单独标来源，便于以后审计"


def test_expand_gap_without_tool_refuses(client, monkeypatch):
    # R34 起词表会自动生长，分数整体抬高；这里要验的是"够不着就是够不着"，
    # 所以把偏置关掉、用一句离所有技能都远的话。
    monkeypatch.setattr(evolve, "_hint_bonus", lambda text, tool: 0.0)
    gid = evolve.record_miss("橘猫为什么偏爱纸箱", None, source="test")
    r = evolve.expand_gap(gid, None, 3, apply=False)
    assert r["ok"] is False and r["error"] == "need_tool"


def test_expand_reports_model_failure_instead_of_inventing(client, monkeypatch):
    gid = evolve.record_miss("模型坏掉时说的", "time.now", source="test")
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("", {"ok": False, "error": "model_gone"}))
    r = evolve.expand_gap(gid, None, 3, apply=False)
    assert r["ok"] is False and r["error"] == "model_gone"
    assert any(g["id"] == gid for g in evolve.gaps()), "没扩出来就别关缺口"


def test_copilot_records_gap_when_nothing_matches(client, monkeypatch):
    from app import ai_copilot
    monkeypatch.setattr(ai_copilot, "plan_any", lambda m: ([], "rules"))
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("没听懂", {"ok": True, "elapsed_ms": 5}))
    events = list(ai_copilot.respond_events(0, "今天天气适合钓鱼吗"))
    assert events[0]["type"] == "plan" and events[0]["calls"] == []
    assert any(g["text"] == "今天天气适合钓鱼吗" for g in evolve.gaps())


def test_gap_endpoints(client, monkeypatch):
    assert client.get("/api/evolve/gaps").status_code == 200
    r = client.post("/api/evolve/miss", json={"text": "接口进来的缺口", "guess_tool": "time.now"})
    gid = r.json()["gap_id"]
    monkeypatch.setattr(ai_local, "chat", lambda msgs, max_tokens=0, temperature=0:
                        ("现在钟点\n几点了呀\n报个时", {"ok": True, "elapsed_ms": 9}))
    e = client.post(f"/api/evolve/gaps/{gid}/expand", json={"n": 3})
    assert e.status_code == 200 and e.json()["added"] == 3
    d = client.post(f"/api/evolve/gaps/{gid}/dismiss")
    assert d.json()["ok"] is True
    nf = client.post("/api/evolve/gaps/999999/expand", json={})
    assert nf.status_code == 404
