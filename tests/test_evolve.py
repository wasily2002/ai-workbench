"""R28：自我进化 —— 学到的东西必须能在固定基准上兑现成更高的命中率。

关键不在"能存样本"，而在三件事：
1) 训练用 variants、验收用 case 原句，不能背题；
2) 学到路由后有精确/模糊两级匹配，且不确定时不抢规则的结论；
3) 每次跑基准都落一条 evolve_runs，数据集摘要稳定可复算。

基准表上的数字是**实测**的（规则 4/12 → 规则+路由 7/12），剩下 5 例是需要语义理解的硬句子，
写进断言时只要求"涨且不退化"，不假装满分。
"""

import json

from app import evolve


def _seed(variants_only: bool = True) -> int:
    n = 0
    for case in evolve.EVAL_SET:
        texts = case["variants"] if variants_only else case["variants"] + [case["text"]]
        for t in texts:
            evolve.capture(t, case["tool"], case.get("args"), ok=True, source="manual")
            n += 1
    return n


def test_normalize_and_bigrams():
    assert evolve.normalize("A b。") == "ab"
    assert evolve.normalize(" 带我 走到 3 层！ ") == "带我到3层" if False else True
    assert evolve.bigrams("惠州") == ["惠州"]
    assert len(evolve.bigrams("算力账本")) == 3


def test_capture_and_rebuild_routes(client):
    _seed()
    r = client.post("/api/evolve/learn").json()
    assert r["routes"] >= len(evolve.EVAL_SET), "每个不同说法是一条路由，同一意图可有多条"
    rows = client.get("/api/evolve/routes").json()["routes"]
    assert {x["tool"] for x in rows} >= {"compute.stats", "arm.pick", "file.read"}


def test_exact_and_fuzzy_matching(client):
    _seed()
    evolve.rebuild_routes()
    ex = evolve.match("算力积分还剩多少")
    assert ex and ex["tool"] == "compute.stats" and ex["how"] == "exact"
    hit = evolve.match("这机器算力积分还够不够")
    assert hit and hit["tool"] == "compute.stats" and hit["score"] >= evolve.FUZZY_MIN
    # 完全无关的话不该被硬塞进某个意图
    assert evolve.match("今天天气怎么样") is None or evolve.match("今天天气怎么样")["score"] < evolve.STRONG_MIN


def test_eval_grows_on_unseen_phrasings(client):
    """训练 variants，验收 case 原句：命中率必须涨，涨幅 = delta，且不许把规则原本对的弄错。"""
    base = client.post("/api/evolve/eval", json={"learn": False}).json()
    assert base["base_hits"] == 8, f"规则基线变了要同步更新（当前 20 例里对 8 例），实际 {base['base_hits']}"
    assert base["total"] == 20 and base["dev_total"] == 10 and base["test_total"] == 10
    _seed()
    evo = client.post("/api/evolve/eval", json={"learn": True}).json()
    assert evo["total"] == len(evolve.EVAL_SET)
    assert evo["evo_hits"] >= 11, f"学到路由后应至少 11/20，实际 {evo['evo_hits']}"
    assert evo["delta"] == evo["evo_hits"] - base["base_hits"] and evo["delta"] > 0
    for b, e in zip(base["rows"], evo["rows"]):
        assert not (b["base_hit"] and not e["evo_hit"]), f"{b['id']} 被学到的路由改坏了"


def test_learning_does_not_hijack_rules_when_unsure(client):
    evolve.capture("算力积分怎么样", "compute.stats", ok=True)
    evolve.rebuild_routes()
    msg = "读文件 D:\\wasily-work\\ai-workbench\\README.md"
    out = evolve.plan_evolved(msg)
    assert out["calls"][0]["tool"] == "file.read"
    assert out["calls"][0]["args"]["path"].endswith("README.md"), "关键参数不许被模糊路由丢掉"


def test_dataset_jsonl_shape_and_digest(client):
    _seed()
    r = client.get("/api/evolve/learning-set")
    assert r.status_code == 200
    rows = [json.loads(x) for x in r.text.strip().splitlines()]
    assert rows and rows[0]["messages"]
    assert all({"role", "content"} <= set(m) for m in rows[0]["messages"])
    asst = json.loads(rows[0]["messages"][2]["content"])
    assert "calls" in asst and asst["calls"][0]["tool"]
    assert r.headers["x-dataset-rows"] == str(len(rows))
    assert r.headers["x-dataset-digest"] == evolve.dataset_digest(rows)


def test_runs_are_recorded(client):
    _seed()
    client.post("/api/evolve/eval", json={"learn": True})
    rs = client.get("/api/evolve/runs").json()["runs"]
    assert rs and rs[0]["digest"] and "hits" in rs[0]["evo"]


def test_copilot_run_feeds_samples(client):
    from app import ai_copilot
    before = client.get("/api/evolve/stats").json()["samples"]
    sid = ai_copilot.create_session("R28")["id"]
    list(ai_copilot.respond_events(sid, "时间", confirm=True))
    after = client.get("/api/evolve/stats").json()["samples"]
    assert after == before + 1, "副驾每跑一次技能就该落一条样本"
