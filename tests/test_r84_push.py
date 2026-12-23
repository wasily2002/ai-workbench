"""R84：撤回从"拉清单"升级为"推事件"。

R83 的撤回要靠被验证方主动来查：查之前那段时间，旧凭证在别人手里照样能用。
这条链上的语义是「从这一刻起作废」，所以撤链方必须**主动广播**；
收到的一方落本地缓存，之后验凭证不必再回源。
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import entity
from app.db import get_conn
from app.main import app

client = TestClient(app)
A = {"X-User-Id": "1"}
B = {"X-User-Id": "2"}


def _setup(name):
    r = client.post("/api/entity", headers=A, json={
        "name": name, "kind": "object", "world_id": "w_r84",
        "capabilities": ["ping"], "visibility": "link",
        "state": {"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 1, "h": 2, "d": 1}},
    })
    assert r.status_code == 200, r.text
    did = r.json()["did"]
    observer = client.get("/api/entity/whoami", headers=B).json()["actor"]
    link = client.post(f"/api/entity/{did}/link", headers=A,
                       json={"to_did": observer, "world_id": "w_r84"}).json()
    rc = client.post(f"/api/entity/{did}/observe", headers=B,
                     json={"camera": {"pos": {"x": 0, "y": 1, "z": 0}, "yaw": 0, "fov_h": 60},
                           "occluders": [], "ttl": 120}).json()
    assert rc.get("proof"), rc
    return did, link, rc


class _Sink:
    """最小可用的回调接收端：只记录收到的信封，便于断言"推到了"。"""

    def __init__(self):
        self.bodies: list[dict] = []
        sink = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                sink.bodies.append(json.loads(self.rfile.read(n) or b"{}"))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/hooks/revocation"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


def test_payload_roundtrip_and_signature():
    """信封自带公钥先验完整性；篡改任一字段摘要就对不上。"""
    did, link, _ = _setup("r84-信封")
    client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    with get_conn() as conn:
        payload = entity.revocation_payload(conn, link["link_id"])
        assert payload["type"] == "revocation" and payload["from_did"] == did
        assert payload["event_hash"], "撤回事件必须能对上账本"
        res = entity.ingest_revocation(conn, payload)
        assert res["ok"] and res["key_source"] == "self_declared"
        bad = dict(payload)
        bad["link_id"] = int(payload["link_id"]) + 1
        with pytest.raises(entity.EntityError) as ei:
            entity.ingest_revocation(conn, bad)
        assert ei.value.code == "digest_mismatch"


def test_strict_ingest_rejects_unknown_signer():
    did, link, _ = _setup("r84-严格")
    client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    with get_conn() as conn:
        payload = entity.revocation_payload(conn, link["link_id"])
        with pytest.raises(entity.EntityError) as ei:
            entity.ingest_revocation(conn, payload, trust={})
        assert ei.value.code == "untrusted_signer"
        from app import node_identity
        ok = entity.ingest_revocation(conn, payload,
                                      trust={node_identity.node_did(): node_identity.public_jwk()})
        assert ok["key_source"] == "explicit"


def test_push_reaches_subscriber_callback():
    sink = _Sink()
    try:
        did, link, _ = _setup("r84-推送")
        r = client.post("/api/entity/revocations/subscribe", headers=B,
                        json={"node_did": "did:wb:peer", "callback": sink.url})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
        assert r.status_code == 200, r.text
        # R85：撤链只入队，投递由队列负责；这里手动把队列走一遍以保持确定性
        assert r.json()["queued"] >= 1, r.json()
        drained = client.post("/api/entity/revocations/drain", headers=B).json()
        assert drained["sent"] >= 1, drained
        assert len(sink.bodies) == 1 and sink.bodies[0]["event"]["link_id"] == link["link_id"]
        subs = client.get("/api/entity/revocations/subscriptions", headers=B).json()
        assert subs["subscriptions"][0]["last_push_ok"] == 1
        # 清订阅，避免污染其它用例
        for s in subs["subscriptions"]:
            client.delete(f"/api/entity/revocations/subscriptions/{s['id']}", headers=B)
    finally:
        sink.close()


def test_push_failure_does_not_rollback_revocation():
    """撤回是已落账的事实；推送失败只记账，不改结论。"""
    did, link, _ = _setup("r84-推送失败")
    client.post("/api/entity/revocations/subscribe", headers=B,
                json={"node_did": "did:wb:dead", "callback": "http://127.0.0.1:9/none"})
    r = client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    assert r.json()["queued"] >= 1
    drained = client.post("/api/entity/revocations/drain", headers=B).json()
    assert drained["failed"] >= 1, drained                 # 死地址：投递失败但撤回成立
    subs = client.get("/api/entity/revocations/subscriptions", headers=B).json()
    assert subs["subscriptions"][0]["last_push_ok"] == 0
    for s in subs["subscriptions"]:
        client.delete(f"/api/entity/revocations/subscriptions/{s['id']}", headers=B)


def test_foreign_revocation_kills_receipt_without_pull():
    """推送到达即作废：本地没有撤过这条链，但收到的对端事件说它死了。"""
    did, link, rc = _setup("r84-远端作废")
    with get_conn() as conn:
        conn.execute("INSERT INTO foreign_revocations(from_did, link_id, source)"
                     " VALUES (?,?,?)", (did, link["link_id"], "did:wb:peer"))
        conn.commit()
        assert link["link_id"] in entity.revoked_ids(conn, did)
    live = client.post("/api/entity/verify-live", json={"receipt": rc}).json()
    assert live["ok"] is False and live["reason"] == "revoked", live


def test_foreign_revocation_is_namespaced():
    """别家的 #1 不是本机的 #1：命名空间错了就等于把合法凭证判死。"""
    did, link, _ = _setup("r84-命名空间")
    with get_conn() as conn:
        conn.execute("INSERT INTO foreign_revocations(from_did, link_id) VALUES (?,?)",
                     ("did:wb:e:someone-else", link["link_id"]))
        conn.commit()
        assert link["link_id"] not in entity.revoked_ids(conn, did)


def test_subscription_validation_and_removal():
    with pytest.raises(entity.EntityError) as ei:
        with get_conn() as conn:
            entity.sub_add(conn, "did:wb:x", "ftp://bad")
    assert ei.value.code == "bad_subscription"
    r = client.post("/api/entity/revocations/subscribe", headers=B,
                    json={"node_did": "did:wb:y", "callback": "http://127.0.0.1:1/a"})
    assert r.status_code == 200
    subs = client.get("/api/entity/revocations/subscriptions", headers=B).json()["subscriptions"]
    sid = [s["id"] for s in subs if s["node_did"] == "did:wb:y"][0]
    assert client.delete(f"/api/entity/revocations/subscriptions/{sid}",
                         headers=B).status_code == 200


def test_incremental_revocation_pull_by_seq():
    """推送断了要能补齐：按账本序号增量拉，不用全量重来。"""
    did, link, _ = _setup("r84-增量")
    client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    full = client.get(f"/api/entity/{did}/revocations").json()["revocations"]
    assert [x["link_id"] for x in full] == [link["link_id"]]
    seq = full[0]["ledger_seq"]
    after = client.get(f"/api/entity/{did}/revocations?since_seq={seq}").json()["revocations"]
    assert after == []
    before = client.get(f"/api/entity/{did}/revocations?since_seq={max(seq - 1, 0)}").json()
    assert len(before["revocations"]) == 1
