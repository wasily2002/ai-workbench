"""R22：算力外包的可验证闭环 —— 任务单 / 签名 / 抽样重算 / 贡献积分。

这些用例关心的是「作弊能不能被发现」，而不是「接口返回 200」：
- 算对了 → 积分 +units，抽中重算一致再 +1；
- 算错一个字节 → 摘要不符 → 驳回、扣分、抽样率回到 100%；
- 换个节点冒名提交 → 409，任务归属不变；
- 签名错 → 不通过（签名与摘要是两件事，缺一不可）。
"""

import base64
import json

from app import compute_verify as verify

BASE = {"span": 6000.0, "res": 65, "relief": 400.0, "seed": 4242}


def _publish(client, tiles):
    r = client.post("/api/compute/outsource/publish",
                    json={"kind": "heightfield", "base": BASE, "tiles": tiles})
    assert r.status_code == 200, r.text
    return r.json()


def _keys():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    k = Ed25519PrivateKey.generate().private_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption()).hex()
    return k, verify.public_key_of(k)


def test_board_publish_and_claim(client):
    pub = _publish(client, [{"cx": 0, "cz": 0}, {"cx": 6000, "cz": 0}])
    assert pub["count"] == 2
    assert all(len(t["spec_digest"]) == 64 for t in pub["tasks"])

    board = client.get("/api/compute/outsource/board?limit=50").json()
    ids = {t["task_id"] for t in board["tasks"]}
    assert {t["task_id"] for t in pub["tasks"]} <= ids
    # 板的 spec 与发布时完全一致（可复现的前提）
    one = next(t for t in board["tasks"] if t["task_id"] == pub["tasks"][0]["task_id"])
    assert one["spec"]["res"] == 65 and one["spec"]["seed"] == 4242
    assert one["spec_digest"] == verify.spec_digest(one["spec"])

    _, pk = _keys()
    c = client.post(f"/api/compute/outsource/tasks/{one['task_id']}/claim",
                    json={"node_id": "node-a", "public_key": pk})
    assert c.status_code == 200 and c.json()["ok"]
    # 别人来领 → 409，归属不被动
    c2 = client.post(f"/api/compute/outsource/tasks/{one['task_id']}/claim", json={"node_id": "node-b"})
    assert c2.status_code == 409


def test_honest_submit_gets_credit_and_sample(client):
    pub = _publish(client, [{"cx": 1200, "cz": 2400}])
    t = pub["tasks"][0]
    sk, pk = _keys()
    spec = t["spec"]
    raw = verify.recompute(spec)
    dg = verify.sha256_hex(raw)
    sig = verify.sign_payload(sk, t["spec_digest"], dg)
    r = client.post(f"/api/compute/outsource/tasks/{t['task_id']}/submit",
                    json={"node_id": "node-honest", "public_key": pk,
                          "payload_b64": base64.b64encode(raw).decode(), "digest": dg, "sig": sig})
    body = r.json()
    assert body["ok"] is True, body
    assert body["signature_ok"] and body["digest_ok"]
    # 首单必然被抽样，且重算一致 → sampled_ok + 额外 1 分
    assert body["sampled"] is True and body["recompute_ok"] is True
    assert body["state"] == "sampled_ok"
    assert body["credit"]["balance"] == t["units"] + 1

    # 重复提交同一任务：幂等拒绝
    r2 = client.post(f"/api/compute/outsource/tasks/{t['task_id']}/submit",
                     json={"node_id": "node-honest", "public_key": pk,
                           "payload_b64": base64.b64encode(raw).decode(), "digest": dg, "sig": sig})
    assert r2.status_code == 409


def test_lying_node_is_caught_by_recompute(client):
    """节点算错一个字节：摘要自洽（它自己声明的），但重算比对必须揭穿。"""
    pub = _publish(client, [{"cx": -1200, "cz": -2400}])
    t = pub["tasks"][0]
    sk, pk = _keys()
    spec = t["spec"]
    raw = bytearray(verify.recompute(spec))
    raw[17] = (raw[17] + 7) % 256                       # 篡改一个采样点
    lie = bytes(raw)
    dg = verify.sha256_hex(lie)
    sig = verify.sign_payload(sk, t["spec_digest"], dg)
    r = client.post(f"/api/compute/outsource/tasks/{t['task_id']}/submit",
                    json={"node_id": "node-liar", "public_key": pk,
                          "payload_b64": base64.b64encode(lie).decode(), "digest": dg, "sig": sig})
    body = r.json()
    assert body["ok"] is False, body
    assert body["digest_ok"] is True                    # 摘要与它自己报的一致
    assert body["sampled"] is True and body["recompute_ok"] is False
    assert body["state"] == "sampled_bad"
    assert body["credit"]["balance"] == 0               # 不加分、也不产生负余额
    assert body["credit"]["failed_total"] >= 1
    assert body["credit"]["sample_rate"] == 1.0         # 信誉掉回 100% 抽查


def test_bad_signature_or_bad_digest_rejected(client):
    pub = _publish(client, [{"cx": 0, "cz": 6000}])
    t = pub["tasks"][0]
    sk, pk = _keys()
    raw = verify.recompute(t["spec"])
    dg = verify.sha256_hex(raw)
    sig = verify.sign_payload(sk, t["spec_digest"], "0" * 64)   # 对错摘要签名
    r = client.post(f"/api/compute/outsource/tasks/{t['task_id']}/submit",
                    json={"node_id": "node-sig", "public_key": pk,
                          "payload_b64": base64.b64encode(raw).decode(), "digest": dg, "sig": sig})
    body = r.json()
    assert body["ok"] is False and body["signature_ok"] is False

    # 声明的 digest 与实际字节不符
    raw2 = verify.recompute(dict(t["spec"], cx=1.0))
    r2 = client.post(f"/api/compute/outsource/tasks/{t['task_id']}/submit",
                     json={"node_id": "node-sig", "public_key": pk,
                           "payload_b64": base64.b64encode(raw2).decode(), "digest": dg,
                           "sig": verify.sign_payload(sk, t["spec_digest"], dg)})
    assert r2.json()["ok"] is False and r2.json()["digest_ok"] is False


def test_node_solve_and_leaderboard(client):
    pub = _publish(client, [{"cx": 300, "cz": 300}, {"cx": 900, "cz": 900}])
    sk, _ = _keys()
    credits = []
    for t in pub["tasks"]:
        r = client.post(f"/api/compute/outsource/tasks/{t['task_id']}/node-solve",
                        json={"node_id": "node-solve", "private_key": sk, "label": "本机"})
        assert r.json()["ok"] is True, r.text
        credits.append(r.json()["credit"]["balance"])
    assert credits[-1] >= credits[0]

    board = client.get("/api/compute/outsource/leaderboard?limit=50").json()
    mine = next(n for n in board["nodes"] if n["node_id"] == "node-solve")
    assert mine["credit"] == credits[-1] and mine["passed"] == 2
    hist = client.get("/api/compute/outsource/credits/node-solve").json()
    assert hist["balance"] == credits[-1] and len(hist["history"]) >= 2
    assert all(h["balance"] >= 0 for h in hist["history"])
    st = board["stats"]
    assert st["tasks"] >= 2 and st["nodes"] >= 1


def test_sampling_rate_decays_with_trust(client):
    assert verify.sample_rate(0, 0) == 1.0
    assert verify.sample_rate(1, 1) == 0.5
    assert verify.sample_rate(3, 3) == 0.125
    assert verify.sample_rate(10, 10) == 0.05        # 下限 5%
    assert verify.sample_rate(10, 2) == 0.25
    # 抽样是确定性的：同一任务重放结论一致
    a = [verify.should_sample(0.5, i, "d" * 64) for i in range(20)]
    b = [verify.should_sample(0.5, i, "d" * 64) for i in range(20)]
    assert a == b and any(a) and not all(a)


def test_unsupported_kind_and_bad_res(client):
    r = client.post("/api/compute/outsource/publish",
                    json={"kind": "render_frame", "base": {}, "tiles": [{}]})
    assert r.status_code == 400
    r2 = client.post("/api/compute/outsource/publish",
                     json={"kind": "heightfield", "base": dict(BASE, res=2048), "tiles": [{}]})
    assert r2.status_code == 400
