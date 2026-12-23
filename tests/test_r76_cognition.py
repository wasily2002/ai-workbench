# -*- coding: utf-8 -*-
"""R76 认知层：元认知三态 / 惊讶门控 / τ 在线更新 / 账本化快记忆。

论文 R75 §3.1 §3.4 §4.1 §4.3 §4.4 §4.5 的可运行对应物；测试只碰 COGNITION_DB 指向的临时库。
"""
import os
import tempfile

import pytest

os.environ.setdefault("COGNITION_DB", os.path.join(tempfile.gettempdir(), "cg-test-r76.db"))
if os.path.exists(os.environ["COGNITION_DB"]):
    os.remove(os.environ["COGNITION_DB"])
os.environ["COGNITION_KEY"] = os.path.join(tempfile.gettempdir(), "cg-test-r76.key")

from app import cognition as cg  # noqa: E402


def test_three_states_follow_confidence():
    assert cg.classify(0.90, 0.62) == cg.KNOW
    assert cg.classify(0.62, 0.62) == cg.KNOW
    assert cg.classify(0.45, 0.62) == cg.LOOKUP
    assert cg.classify(0.34, 0.62) == cg.LOOKUP
    assert cg.classify(0.10, 0.62) == cg.UNKNOWN
    assert cg.classify(None, 0.62) == cg.UNKNOWN


def test_hysteresis_holds_know_state():
    # 0.59 在默认门槛下不算「知道」，但已经在 KNOW 态的实体不该立刻掉出去
    assert cg.classify(0.59, 0.62) == cg.LOOKUP
    assert cg.classify(0.59, 0.62, prev_state=cg.KNOW) == cg.KNOW


def test_surprise_is_one_minus_confidence():
    assert cg.surprise(0.75) == pytest.approx(0.25)
    assert cg.surprise(None) == 1.0


def test_gate_only_opens_when_surprised():
    assert cg.needs_lookup(cg.LOOKUP, 0.55, 0.62) is True
    assert cg.needs_lookup(cg.KNOW, 0.10, 0.62) is False
    assert cg.needs_lookup(cg.UNKNOWN, 0.95, 0.62) is False, "承认不知道时不该乱查"


def test_tau_moves_in_the_right_direction_and_is_clamped():
    assert cg._tau_step(0.62, True) < 0.62      # 答对 → 更敢答
    assert cg._tau_step(0.62, False) > 0.62     # 答错 → 更谨慎
    assert cg._tau_step(0.62, None) == 0.62     # 没有结果就不动
    assert cg._tau_step(cg.TAU_MAX, False) == cg.TAU_MAX
    assert cg._tau_step(cg.TAU_MIN, True) == cg.TAU_MIN


def test_confidence_penalises_ambiguous_rank():
    s1, g1 = cg._confidence([{"score": 0.70, "gap": 0.30}])
    s2, g2 = cg._confidence([{"score": 0.70, "gap": 0.001}])
    assert s1 > s2, "两名几乎并列时必须下调置信度"
    assert cg._confidence([]) == (None, 0.0)


def test_memory_is_signed_and_verifiable():
    rec = cg.remember("报价页默认只显示上传入口", "上传成功后再展示解析内容", "http://local/doc/1", 0)
    hits = cg.recall("报价页 上传入口")
    assert hits and hits[0]["verified"] is True
    assert len(rec["sig"]) == 32 and rec["content_hash"]


def test_tampered_memory_is_rejected():
    import sqlite3
    rec = cg.remember("篡改测试", "原值", "http://local/doc/2", 0)
    with sqlite3.connect(os.environ["COGNITION_DB"]) as c:
        c.execute("UPDATE cognition_memory SET value='被改过的值' WHERE id=?", (rec["id"],))
    assert all(h["key"] != "篡改测试" for h in cg.recall("篡改测试")), "签名不符的记录不许进入回答"


def test_expired_memory_is_rejected():
    rec = cg.remember("过期测试", "值", "http://local/doc/3", ttl=1)
    import sqlite3
    with sqlite3.connect(os.environ["COGNITION_DB"]) as c:
        c.execute("UPDATE cognition_memory SET ts='2000-01-01T00:00:00+00:00' WHERE id=?", (rec["id"],))
    assert all(h["id"] != rec["id"] for h in cg.recall("过期测试"))


def test_outcome_updates_tau_and_is_recorded():
    out = cg.judge("把这一段改成摘要", save=True)
    assert out["state"] in (cg.KNOW, cg.LOOKUP, cg.UNKNOWN)
    assert "id" in out
    tau0 = cg.stats()["tau"]
    r = cg.outcome(out["id"], ok=False)
    assert r["tau"] >= tau0
    st = cg.stats()
    assert st["total"] >= 1 and st["window"] >= 1
    assert 0.0 <= st["trigger_rate"] <= 1.0


def test_forget_removes_memory():
    rec = cg.remember("删除测试", "值", "http://local/doc/4", 0)
    cg.forget(rec["id"])
    assert all(h["id"] != rec["id"] for h in cg.recall("删除测试"))
