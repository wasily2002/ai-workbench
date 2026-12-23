"""R88：撤回中继（NAT 穿透）与新鲜度/时钟参数。

三条要守的东西：

  1. **中继只是哑管道**：不验签、不改字段、按 ref 去重；收件方仍要自己验签。
     "中继被接管"最多是"多发/少发"，不能变成"伪造"。
  2. **长轮询是等待，不是轮询**：事件在等待中到达必须**立刻**返回（不是等到超时），
     否则 NAT 后面的节点会多出整整一个 wait 的延迟。
  3. **新鲜度与过期是两件事**：`expired` 是签发方的承诺（+ `skew` 容忍），
     `stale` 是收件方自己的口径（`max_age`）。默认 0 → 与 R87 逐字节一致。
"""
from __future__ import annotations

import json
import threading
import time

from fastapi.testclient import TestClient

from app import entity, revrelay, revpush
from app.db import get_conn
from app.main import app

client = TestClient(app)
A = {"X-User-Id": "1"}
B = {"X-User-Id": "2"}


def _clear():
    with get_conn() as conn:
        conn.execute("DELETE FROM relay_events")
        conn.execute("DELETE FROM relay_cursor")
        conn.execute("DELETE FROM push_jobs")
        conn.commit()


def _payload(link_id: int = 1, from_did: str = "did:wb:e:relay-a"):
    """中继只要求"像一条签名信封"，不要求它真的能验签（验签是收件方的事）。"""
    return {"type": "revocation", "from_did": from_did, "to_did": "did:wb:e:peer",
            "link_id": link_id, "world_id": "w_r88", "ledger_seq": 1,
            "event_hash": "h", "event_signature": "s", "revoked_at": "2026-12-23 00:00:00",
            "issued_at": int(time.time()), "signer": "did:wb:node-a",
            "message": "m", "signature": "sig"}


def test_publish_dedupes_by_ref():
    """同一事件重复 publish 只占一个 seq——重投不该在中继里堆成两行。"""
    _clear()
    try:
        p = _payload(7)
        a = client.post("/api/revrelay/publish", json={"event": p}).json()
        b = client.post("/api/revrelay/publish", json={"event": p}).json()
        assert a["ok"] and a["dup"] is False and b["dup"] is True, (a, b)
        assert a["seq"] == b["seq"]
        with get_conn() as conn:
            assert conn.execute("SELECT COUNT(*) FROM relay_events").fetchone()[0] == 1
    finally:
        _clear()


def test_publish_rejects_unsigned_and_batch_aggregates():
    """没有签名的东西不许排队；批量里坏一条只记原因，不退整批。"""
    _clear()
    try:
        assert client.post("/api/revrelay/publish",
                           json={"event": {"type": "revocation", "from_did": "x"}}
                           ).status_code == 422
        assert client.post("/api/revrelay/publish", json={}).status_code == 422
        out = client.post("/api/revrelay/publish",
                          json={"events": [_payload(1), {"type": "nope"}]}).json()
        assert out["count"] == 2 and out["ok"] is False, out
        assert out["items"][0]["ok"] is True and out["items"][1]["ok"] is False
    finally:
        _clear()


def test_poll_returns_after_since_and_advances_cursor():
    """`since` 之后的事件按 seq 升序返回，`cursor` 指向最后一条。"""
    _clear()
    try:
        # seq 是 AUTOINCREMENT，DELETE 不回退；只断言"游标走到 head"这个语义
        for i in range(3):
            client.post("/api/revrelay/publish", json={"event": _payload(i + 1)})
        out = client.get("/api/revrelay/poll?since=0&wait=0").json()
        assert [e["link_id"] for e in out["events"]] == [1, 2, 3]
        assert out["cursor"] == out["head"] and len(out["events"]) == 3, out
        again = client.get(f"/api/revrelay/poll?since={out['cursor']}&wait=0").json()
        assert again["events"] == [] and again["timeout"] is True
    finally:
        _clear()


def test_long_poll_returns_immediately_when_event_arrives():
    """等待中到达的事件必须立刻回：这是 NAT 穿透的时延关键，不是"轮询周期"。

    不起第二个进程：`get_poll` 是 async 的，在同一个事件循环里并发跑它、再从主流程
    写库，就能测出"挂着的连接什么时候被唤醒"。用线程 + 同步 TestClient 反而测不出来
    （TestClient 会同步阻塞）。
    """
    import asyncio

    from app.revrelay_api import get_poll

    _clear()
    try:
        async def race():
            task = asyncio.create_task(get_poll(since=0, wait=6, limit=128,
                                                x_relay_token=None))
            await asyncio.sleep(0.5)
            t_publish = time.perf_counter()
            with get_conn() as conn:
                revrelay.publish(conn, _payload(42))
            out = await task
            return out, time.perf_counter() - t_publish

        out, dt = asyncio.run(race())
        assert out.get("events") and out["events"][0]["link_id"] == 42, out
        assert dt < 1.0, f"事件写入后 {dt:.2f} s 才返回，长轮询退化成轮询了"
        assert out["cursor"] == out["head"]
    finally:
        _clear()


def test_apply_batch_separates_new_dup_and_bad():
    """中继给的东西一律当不可信输入：坏的计数进 bad，不影响好的落库。"""
    _clear()
    try:
        good = _signed_payload("r88-中继甲")
        bad = json.loads(json.dumps(good))
        bad["link_id"] = 99999
        bad["message"] = "tampered"
        with get_conn() as conn:
            out = revrelay.apply_batch(conn, [good, bad])
            assert out["new"] == 1 and out["bad"] == 1, out
            again = revrelay.apply_batch(conn, [good])
            assert again["new"] == 0 and again["dup"] == 1, again
            revrelay.cursor_set(conn, 5)
            assert revrelay.cursor_get(conn) == 5
            revrelay.cursor_set(conn, 9)
            assert revrelay.cursor_get(conn) == 9
    finally:
        _clear()


def test_verify_receipt_skew_tolerates_clock_drift():
    """`expires_at` 已过 5 s：skew=0 判 expired，skew=10 放行——但不许把签名放宽。"""
    now = int(time.time())
    core = {"did": "did:wb:e:r88", "kind": "object", "capabilities": ["describe"],
            "state": {}, "link_id": 1, "link_seq": 1, "via": "linked", "world_id": "w_r88",
            "issued_at": now - 10, "expires_at": now - 5}
    proof = entity._sign_body(core)
    assert proof, "签名不可用"
    body = {**core, "proof": proof}
    assert entity.verify_receipt(body, jwk=proof["jwk"])["reason"] == "expired"
    out = entity.verify_receipt(body, jwk=proof["jwk"], skew=10)
    assert out["ok"] is True and out["reason"] == "valid", out
    # 签名仍然要真：改一个字段就废
    bad = json.loads(json.dumps(body))
    bad["capabilities"] = ["describe", "revoke"]
    assert entity.verify_receipt(bad, jwk=proof["jwk"], skew=10)["reason"] == "digest_mismatch"


def test_verify_receipt_max_age_is_the_receiver_rule():
    """`max_age` 是收件方口径：签发方给了 60 s，我这边只认 5 s 就必须 stale。"""
    now = int(time.time())
    core = {"did": "did:wb:e:r88b", "kind": "object", "capabilities": ["describe"],
            "state": {}, "link_id": 2, "link_seq": 1, "via": "linked", "world_id": "w_r88",
            "issued_at": now - 20, "expires_at": now + 40}
    proof = entity._sign_body(core)
    body = {**core, "proof": proof}
    assert entity.verify_receipt(body, jwk=proof["jwk"])["ok"] is True
    out = entity.verify_receipt(body, jwk=proof["jwk"], max_age=5)
    assert out["ok"] is False and out["reason"] == "stale", out
    assert out["age_s"] >= 20 and out["max_age"] == 5
    # 端点透传两个参数
    r = client.post("/api/entity/verify-receipt", json={"receipt": body, "max_age": 5})
    assert r.json()["reason"] == "stale", r.json()


def _signed_payload(name: str) -> dict:
    """真做一条能验签的撤回信封：建实体 → 建链 → 撤链 → 取信封。"""
    ent = client.post("/api/entity", headers=A, json={
        "name": name, "kind": "object", "world_id": "w_r88",
        "capabilities": ["describe"], "visibility": "link"}).json()
    who = client.get("/api/entity/whoami", headers=A).json()["actor"]
    link = client.post(f"/api/entity/{ent['did']}/link", headers=A,
                       json={"to_did": who, "world_id": "w_r88"}).json()
    client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    with get_conn() as conn:
        return entity.revocation_payload(conn, link["link_id"])
