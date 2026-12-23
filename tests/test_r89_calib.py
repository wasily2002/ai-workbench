"""R89：置信度口径与校准。

这一轮的测试重点不是"函数能跑"，而是**两个真 bug 不许回来**：
1. 快记忆曾经对任何问题都返回 0.86（因为拿 1500 字正文的 dice 当准入）；
2. 检索落库曾经不设准入（域外问题也会被存成"答案"，第二次问就变成"我知道"）。
"""
from __future__ import annotations

import pytest

from app import calib, cognition


@pytest.fixture
def clean_mem():
    """快记忆与认知状态在每个用例前清空：这一轮测的都是"准入/口径"，脏数据会直接毁掉断言。"""
    def _clear():
        with cognition._db() as c:
            c.execute("DELETE FROM cognition_memory")
            c.execute("DELETE FROM cognition_state")
            c.commit()
    _clear()
    yield
    _clear()


# ---------------- 纯函数：保序回归 / 插值 / ECE ----------------

def test_pava_merges_violation_and_stays_monotone():
    # 后两档反了（0.9 处正确率只有 0.2）→ 必须并成一块取加权平均；前面 0.1 不动
    pts = [(0.2, 0.1, 10), (0.5, 0.9, 10), (0.9, 0.2, 10)]
    table = calib.pava(pts)
    ys = [y for _, y in table]
    assert all(ys[i] <= ys[i + 1] + 1e-9 for i in range(len(ys) - 1))
    assert table[0] == (0.2, 0.1)
    assert table[-1][1] == pytest.approx(0.55, abs=1e-3)   # (0.9+0.2)/2
    assert table[-1][0] == 0.9


def test_pava_keeps_order_when_already_monotone():
    table = calib.pava([(0.2, 0.1, 5), (0.6, 0.5, 5), (0.9, 0.9, 5)])
    assert [y for _, y in table] == pytest.approx([0.1, 0.5, 0.9], abs=1e-3)


def test_apply_clamps_and_interpolates():
    table = [[0.5, 0.2], [0.9, 0.8]]
    assert calib.apply(0.1, table) == 0.2          # 表外左端点截断，不外推
    assert calib.apply(0.99, table) == 0.8         # 右端点截断
    assert calib.apply(0.7, table) == pytest.approx(0.5, abs=1e-3)
    assert calib.apply(0.7, None) == 0.7           # 没表就是恒等
    assert calib.apply(None, table) is None


def test_ece_matches_hand_computation():
    # 分数 0.9 两题全错，0.6 两题全对：两箱，各半
    pairs = [(0.9, 0), (0.9, 0), (0.6, 1), (0.6, 1)]
    # 箱 0.9: |0 - 0.9| = 0.9；箱 0.6: |1 - 0.6| = 0.4 → 平均 0.65
    assert calib.ece(pairs) == pytest.approx(0.65, abs=1e-6)
    assert calib.ece([]) == 0.0


def test_risk_coverage_is_sorted_by_confidence():
    pairs = [(0.9, 1), (0.8, 1), (0.7, 0), (0.2, 0)]
    curve = {r["coverage"]: r["risk"] for r in calib.risk_coverage(pairs)}
    assert curve[0.1] == 0.0        # 只答最自信的那一条，且它是对的
    assert curve[1.0] == 0.5        # 全答：4 条错 2 条


# ---------------- 拟合纪律：不够就不拟合 ----------------

def test_fit_refuses_too_few():
    out = calib.fit([(0.9, 1)] * 5)
    assert out["ok"] is False and out["reason"] == "too_few"


def test_fit_refuses_single_label():
    out = calib.fit([(0.9, 1)] * calib.MIN_SAMPLES)
    assert out["ok"] is False and out["reason"] == "single_label"


def test_fit_reports_ece_drop():
    pairs = [(0.9, 1)] * 6 + [(0.9, 0)] * 6 + [(0.4, 0)] * 6
    out = calib.fit(pairs)
    assert out["ok"] is True
    assert out["ece_cal"] <= out["ece_raw"] + 1e-9


# ---------------- 落库状态：未拟合不许启用 ----------------

def test_set_enabled_requires_fit(clean_mem):
    assert calib.set_enabled(True)["ok"] is False
    assert calib.set_enabled(True)["reason"] == "not_fitted"
    assert calib.status()["enabled"] is False


def test_calibrate_identity_when_disabled(clean_mem):
    assert calib.calibrate(0.83) == 0.83


def test_save_fit_then_enable_then_calibrate(clean_mem):
    pairs = [(0.9, 1)] * 6 + [(0.9, 0)] * 6 + [(0.4, 0)] * 6
    saved = calib.save_fit(calib.fit(pairs), enable=True, criteria={"C1": True})
    assert saved["ok"] is True and saved["status"]["enabled"] is True
    assert saved["status"]["fitted"] is True
    # 0.9 那一档的校准值 = 6/12 = 0.5
    assert calib.calibrate(0.9) == pytest.approx(0.5, abs=1e-3)
    assert calib.set_enabled(False)["ok"] is True
    assert calib.calibrate(0.9) == 0.9


# ---------------- bug 1 回归：快记忆不许"永远知道" ----------------

def test_memory_confidence_is_zero_for_unrelated_question(clean_mem):
    cognition.remember("工作台主色是什么蓝色", "主色是 #2f6bff，深底 #060b14。", "docs/ui.md")
    assert cognition.memory_confidence("工作台主色是什么蓝色") == pytest.approx(0.86)
    # 同一批词全都不在，必须拿 0 分——这就是原来给 0.86 的那种问题
    assert cognition.memory_confidence("唐朝第三个皇帝是谁") == 0.0
    # 只在 value 里出现、key 里没有：也不许当成"问的是同一件事"
    assert cognition.memory_confidence("深底是什么颜色") == 0.0


def test_recall_exposes_key_score(clean_mem):
    cognition.remember("跑道多长", "跑道 2600 m。", "")
    hits = cognition.recall("跑道多长", k=1)
    assert hits and hits[0]["key_score"] == pytest.approx(1.0, abs=1e-3)


# ---------------- bug 2 回归：落库要有准入 ----------------

def test_lookup_does_not_store_irrelevant_hit(clean_mem, monkeypatch):
    # 让文档层返回一段和问题无关的东西，模拟"随手抓到的文档"
    monkeypatch.setattr(cognition, "recall", lambda q, k=5: [])
    monkeypatch.setattr(cognition, "doc_lookup",
                        lambda q, k=3, personas=None: [{"title": "无关", "url": "",
                                                        "snippet": "港口调度与集装箱堆场", "tier": "doc"}])
    got = cognition.lookup("贝尔不等式说明了什么", budget=2, allow_web=False)
    assert got["skipped_irrelevant"] >= 1
    assert got["stored"] == []
    with cognition._db() as c:
        n = c.execute("SELECT COUNT(*) FROM cognition_memory").fetchone()[0]
    assert n == 0


def test_lookup_stores_when_evidence_matches(clean_mem, monkeypatch):
    monkeypatch.setattr(cognition, "recall", lambda q, k=5: [])
    monkeypatch.setattr(cognition, "doc_lookup",
                        lambda q, k=3, personas=None: [{"title": "跑道", "url": "",
                                                        "snippet": "跑道长 2600 米，带 PAPI 灯。", "tier": "doc"}])
    got = cognition.lookup("跑道有多长", budget=2, allow_web=False)
    assert got["stored"]
    assert cognition.memory_confidence("跑道有多长") == pytest.approx(0.86)


def test_lookup_ignores_memory_with_low_key_score(clean_mem, monkeypatch):
    """value 撞上、key 不对的旧记忆，不许挤掉真正能答的文档。"""
    cognition.remember("撤回事件是怎么推到别的节点的", "【报告】死信队列与令牌桶", "")
    monkeypatch.setattr(cognition, "doc_lookup",
                        lambda q, k=3, personas=None: [{"title": "SABER", "url": "",
                                                        "snippet": "沙特 SABER PCoC 一年有效", "tier": "doc"}])
    got = cognition.lookup("SABER 认证怎么分阶段", budget=2, allow_web=False)
    titles = [h["title"] for h in got["hits"]]
    assert "SABER" in titles


# ---------------- 口径：支持度 ----------------

def test_support_score_bounds():
    assert cognition.support_score("", [{"snippet": "x"}]) == 0.0
    assert cognition.support_score("跑道长度", []) == 0.0
    refs = [{"title": "", "snippet": "跑道长度 2600 米"}]
    assert cognition.support_score("跑道长度", refs) == pytest.approx(1.0)
    half = cognition.support_score("跑道长度和航站楼", refs)
    assert 0.0 < half < 1.0


def test_judge_support_mode_reports_mode_and_raw(clean_mem, monkeypatch):
    monkeypatch.setattr(cognition, "memory_confidence", lambda q, floor=0.62: 0.0)
    monkeypatch.setattr(cognition, "lookup",
                        lambda q, budget=3, allow_web=True: {"hits": [], "tiers": [], "web_error": ""})
    out = cognition.judge("火星的重力是多少", save=False, allow_web=False, score_mode="support")
    assert out["score_mode"] == "support"
    assert out["score_raw"] == out["score"]
    assert out["state"] in (cognition.KNOW, cognition.LOOKUP, cognition.UNKNOWN)


def test_judge_calibration_off_by_default_is_identity(clean_mem, monkeypatch):
    """关闭校准时 judge() 的分数必须与 R88 逐字节一致（identity），
    打开后才走表——否则"默认关"就成了一句空话。"""
    monkeypatch.setattr(cognition, "memory_confidence", lambda q, floor=0.62: 0.0)
    off = cognition.judge("跑道有多长", save=False, allow_web=False)
    assert off["calibrated"] is False
    assert off["score"] == off["score_raw"]

    pairs = [(0.9, 1)] * 6 + [(0.9, 0)] * 6 + [(0.4, 0)] * 6
    calib.save_fit(calib.fit(pairs), enable=True)
    on = cognition.judge("跑道有多长", save=False, allow_web=False)
    assert on["score_raw"] == off["score"]
    assert 0.0 <= on["score"] <= 1.0
    calib.set_enabled(False)

