"""R29：换表征 —— 向量一路必须真接进规划器，且模型不可用时如实标注"未测"。

这里的向量用**手工构造的**假向量验证机制（谁近就选谁），真模型的数字在
`docs/EVOLVE.md` 里按实测写，不靠单测假装。
"""

import json

from app import evolve


def test_build_vectors_stores_dim_and_model(client, monkeypatch):
    from app import ai_local
    evolve.capture("算力积分还剩多少", "compute.stats", ok=True)
    evolve.capture("这栋楼有几层", "room.list", ok=True)
    evolve.rebuild_routes()
    monkeypatch.setattr(ai_local, "embed", lambda texts: [[0.1] * 8 for _ in texts])
    monkeypatch.setattr(ai_local, "embed_status", lambda: {"model": "fake.gguf"})
    r = evolve.build_vectors()
    assert r["ok"] and r["vectors"] == evolve.stats()["routes"] and r["dim"] == 8
    with evolve.get_conn() as conn:
        rows = conn.execute("SELECT route_id, dim, model FROM route_vectors").fetchall()
    assert rows and all(x["dim"] == 8 and x["model"] == "fake.gguf" for x in rows)
    assert evolve.build_vectors()["vectors"] == 0, "已算过的路由不该重复算"


def test_hybrid_picks_the_vector_neighbour(client):
    evolve.capture("甲句", "time.now", ok=True)
    evolve.capture("乙句", "room.list", ok=True)
    evolve.rebuild_routes()
    rows = evolve.routes()
    index = []
    for r in rows:
        index.append({**r, "vec": [1.0, 0.0] if r["tool"] == "time.now" else [0.0, 1.0]})
    hit = evolve.hybrid_match("完全不相干的一句话", vec=[0.98, 0.02], index=index)
    assert hit and hit["tool"] == "time.now" and hit["how"] == "vector"


def test_hybrid_falls_back_when_no_vector(client):
    evolve.capture("算力积分还剩多少", "compute.stats", ok=True)
    evolve.rebuild_routes()
    hit = evolve.hybrid_match("算力积分怎么样", vec=None, index=None) if False else None
    # 没有向量索引时 hybrid_match 返回 None，规划器退回规则
    assert evolve.hybrid_match("算力积分怎么样", vec=[1.0], index=[]) is None
    out = evolve.plan_hybrid_with("时间", [1.0], [])
    assert out["source"] == "rules" and out["calls"][0]["tool"] == "time.now"


def test_eval_marks_vector_unavailable_honestly(client):
    evolve.capture("算力积分还剩多少", "compute.stats", ok=True)
    r = client.post("/api/evolve/eval", json={"learn": True}).json()
    # conftest 关掉了向量：不给假数字，只说未测
    assert r["vec_available"] is False and r["vec_hits"] is None and r["vec_rate"] is None
    assert r["vec_note"]
    assert all(row["vec_hit"] is None for row in r["rows"])


def test_eval_runs_vector_when_ready(client, monkeypatch):
    from app import ai_local
    evolve.capture("算力积分还剩多少", "compute.stats", ok=True)
    evolve.capture("现在时间", "time.now", ok=True)
    cnt = {"n": 0}

    def fake_embed(texts):
        cnt["n"] += 1
        return [[1.0 if "算力" in t else 0.0, 1.0 if "时间" in t else 0.0, 0.5] for t in texts]

    monkeypatch.setattr(ai_local, "embed", fake_embed)
    monkeypatch.setattr(ai_local, "embed_status", lambda: {"model": "fake.gguf"})
    monkeypatch.setattr(evolve, "embed_ready", lambda: True)
    r = client.post("/api/evolve/eval", json={"learn": True}).json()
    assert r["vec_available"] is True and r["vec_hits"] is not None
    assert r["digest"] and all(row["vec_hit"] in (True, False) for row in r["rows"])
    assert cnt["n"] >= 2, "查询向量应批量算一次"
    run = client.get("/api/evolve/runs").json()["runs"][0]
    assert run["vec"]["available"] is True


def test_rebuild_invalidates_stale_vectors(client, monkeypatch):
    from app import ai_local
    evolve.capture("算力积分还剩多少", "compute.stats", ok=True)
    evolve.rebuild_routes()
    monkeypatch.setattr(ai_local, "embed", lambda texts: [[0.2] * 4 for _ in texts])
    monkeypatch.setattr(ai_local, "embed_status", lambda: {"model": "fake.gguf"})
    evolve.build_vectors()
    assert evolve.stats()["vectors"] == evolve.stats()["routes"] > 0
    evolve.rebuild_routes()          # 路由 id 重排 → 旧向量必须作废
    assert evolve.stats()["vectors"] == 0
