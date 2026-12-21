"""R30：阈值标定、路由来源与"干净"评测列。

这一轮的三个东西都必须能测：
1. 标定只吃 dev 集、按工具落表，且样本不足时退回全局；
2. 演示路由不能进严格索引（否则基准集自己给自己打分）；
3. 评测要同时给 dev/test 两边的数，混着报就等于没说。
"""

import json

import pytest

from app import ai_local, evolve


def _mkindex(rows):
    """手搓索引：不碰模型，专测判定逻辑。"""
    return [{"id": i, "text": t, "tool": tool, "args": {}, "weight": 1.0,
             "source": "seed", "vec": v} for i, (t, tool, v) in enumerate(rows)]


def _oracle(monkeypatch):
    """给每句话一个"正确工具"的 one-hot 向量：让标定看到一个可分的世界。"""
    tools = sorted({c["tool"] for c in evolve.EVAL_SET} | {t for _, t, _ in evolve.ROUTE_BANK})
    where = {c["text"]: c["tool"] for c in evolve.EVAL_SET}
    where.update({t: tool for t, tool, _ in evolve.ROUTE_BANK})

    def vec(text):
        tool = where.get(text)
        if tool is None:
            return [0.0] * len(tools)
        return [1.0 if i == tools.index(tool) else 0.0 for i in range(len(tools))]

    idx = [{"id": i, "text": t, "tool": tool, "args": {}, "weight": 1.0, "source": "seed",
            "vec": vec(t)} for i, (t, tool, _) in enumerate(evolve.ROUTE_BANK)]
    monkeypatch.setattr(evolve, "embed_ready", lambda: True)
    monkeypatch.setattr(evolve, "build_vectors", lambda force=False: {"ok": True})
    monkeypatch.setattr(evolve, "vector_index", lambda strict=False: idx)
    monkeypatch.setattr(ai_local, "embed", lambda texts: [vec(t) for t in texts])
    monkeypatch.setattr(ai_local, "embed_status", lambda: {"model": "fake.gguf"})


def test_calibrate_writes_global_row_and_respects_range(client, monkeypatch):
    _oracle(monkeypatch)
    r = evolve.calibrate()
    assert r.get("dev_cases") == sum(1 for c in evolve.EVAL_SET if c["split"] == "dev") == 10
    table = evolve.calib()
    assert "*" in table, "全局兜底必须永远存在"
    assert 0.35 <= table["*"]["floor"] <= 0.95
    assert table["*"]["margin"] >= 0.01


def test_calibrate_refuses_without_embedding(client, monkeypatch):
    monkeypatch.setattr(evolve, "embed_ready", lambda: False)
    r = evolve.calibrate()
    assert r["ok"] is False and r["error"] == "no_embedding"


def test_plan_calibrated_reports_why_it_was_rejected(client):
    idx = _mkindex([("算力账本翻出来看看", "compute.stats", [1.0, 0.0]),
                    ("算力积分怎么样", "compute.board", [0.99, 0.05])])
    table = {"*": {"floor": 0.99, "margin": 0.05}}          # floor 高到没人敢用
    out = evolve.plan_calibrated("算力", vec=[1.0, 0.0], index=idx, table=table)
    assert out["source"] == "rules" and "rejected" in out
    rej = out["rejected"]
    assert set(rej) == {"tool", "score", "gap", "floor", "margin"}
    assert rej["score"] < rej["floor"] or rej["gap"] < rej["margin"], "拒绝必须给出真实理由"

    loose = {"*": {"floor": 0.05, "margin": 0.0}}          # floor 故意压到很低
    ok = evolve.plan_calibrated("算力", vec=[1.0, 0.0], index=idx, table=loose)
    top = evolve.hybrid_rank("算力", vec=[1.0, 0.0], index=idx)[0]["tool"]
    assert ok["source"] == "calibrated" and ok["calls"][0]["tool"] == top


def test_demo_routes_are_marked_and_kept_out_of_strict_index(client, monkeypatch):
    evolve.capture("演示专用说法", "time.now", ok=True, source="demo")
    evolve.capture("真机跑过的一句话", "workspace.overview", ok=True, source="run")
    evolve.rebuild_routes()
    src = {r["text"]: r["source"] for r in evolve.routes()}
    assert src["演示专用说法"] == "demo"
    assert src["真机跑过的一句话"] == "run"

    monkeypatch.setattr(ai_local, "embed", lambda texts: [[0.1, 0.9] for _ in texts])
    monkeypatch.setattr(ai_local, "embed_status", lambda: {"model": "fake.gguf"})
    evolve.build_vectors()
    full = {r["text"] for r in evolve.vector_index()}
    strict = {r["text"] for r in evolve.vector_index(strict=True)}
    assert "演示专用说法" in full and "演示专用说法" not in strict
    assert "真机跑过的一句话" in strict


def test_seed_bank_is_idempotent_and_not_demo(client):
    # 会话级共享测试库，别的用例可能已经灌过出厂短语，所以先清干净再验证"灌一次"的行为
    with evolve.get_conn() as conn:
        conn.execute("DELETE FROM evolve_samples WHERE source='seed'")
        conn.execute("DELETE FROM learned_routes WHERE source='seed'")
        conn.commit()
    before = evolve.stats()["samples"]
    evolve.seed_bank()
    mid = evolve.stats()["samples"]
    evolve.seed_bank()
    after = evolve.stats()["samples"]
    assert mid > before and after == mid, "同一句话反复灌不该一直加样本"
    with evolve.get_conn() as conn:
        rows = conn.execute("SELECT DISTINCT source FROM evolve_samples WHERE source='seed'").fetchall()
    assert rows, "出厂短语要单独标 source='seed'"


def test_eval_reports_splits_and_clean_column(client, monkeypatch):
    monkeypatch.setattr(evolve, "embed_ready", lambda: True)
    monkeypatch.setattr(evolve, "build_vectors", lambda force=False: {"ok": True})
    monkeypatch.setattr(ai_local, "embed", lambda texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(ai_local, "embed_status", lambda: {"model": "fake.gguf"})
    r = client.post("/api/evolve/eval", json={"learn": False}).json()
    for k in ("vec_hits", "cal_hits", "clean_hits"):
        assert r[k] is not None, k
    for k in ("base", "evo", "vec", "cal", "clean"):
        s = r["splits"][k]
        assert s["dev"]["total"] == 10 and s["test"]["total"] == 10
    assert r["total"] == r["dev_total"] + r["test_total"] == 20
    row = r["rows"][0]
    assert {"split", "clean_hit", "base_hit", "vec_hit", "cal_hit"} <= set(row)
    assert all(x["split"] in ("dev", "test") for x in r["rows"])


def test_calibration_endpoints(client):
    assert client.get("/api/evolve/calibration").json()["table"] is not None
    r = client.post("/api/evolve/calibrate")
    assert r.status_code == 200
    body = r.json()
    assert "ok" in body and "table" in body
