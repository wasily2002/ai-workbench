"""P6-6 事件签名：谁写的、有没有被改，一次验清。"""
import json

from app import node_identity
from app.db import get_conn
from app.ledger import (attest_unsigned, canonical_body, event_hash, export_chain,
                        verify_chain, verify_remote)


def _world(tag="sig"):
    import itertools
    tag = f"{tag}_{next(_counter)}"
    from app.worlds_api import _emit_event
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO worlds(world_id, tenant_id, name, manifest_hash, visibility) "
                     "VALUES (?, 'default', ?, 'h', 'private')", (tag, tag))
        _emit_event(conn, tag, "world_created", {"name": tag}, 0)
        _emit_event(conn, tag, "file_added", {"file_id": 7}, 0)
        conn.commit()
    return tag


import itertools  # noqa: E402
_counter = itertools.count(1)


def test_new_events_are_signed_by_node(client):
    w = _world()
    did = node_identity.node_did()
    with get_conn() as conn:
        v = verify_chain(conn, w)
        assert v["ok"] is True, v
        assert v["signed"] == 2 and v["unsigned"] == 0
        rows = conn.execute("SELECT did, signature, seq, hash FROM world_events "
                            "WHERE world_id=? ORDER BY seq", (w,)).fetchall()
        for r in rows:
            assert r["did"] == did and r["signature"]
            assert node_identity.verify_event(node_identity.public_jwk(), w, r["seq"], r["hash"], r["signature"])


def test_signature_detects_foreign_hash(client):
    """把签名换到别的事件上（内容没变，位置变了）→ 必须失败。"""
    w = _world()
    with get_conn() as conn:
        rows = conn.execute("SELECT id, seq, signature FROM world_events WHERE world_id=? ORDER BY seq",
                            (w,)).fetchall()
        conn.execute("UPDATE world_events SET signature=? WHERE id=?", (rows[0]["signature"], rows[1]["id"]))
        conn.commit()
        v = verify_chain(conn, w)
        assert v["ok"] is False and v["error"] == "signature_invalid"


def test_remote_verify_accepts_signers_and_rejects_forgery(client):
    w = _world()
    with get_conn() as conn:
        p = export_chain(conn, w, 0, 100)
    assert p["signers"] and p["signers"][0]["did"] == node_identity.node_did()
    assert verify_remote(p["events"], p["head"]["hash"], p["signers"])["ok"] is True

    # 伪造：换一把公钥但保留原 DID → 公钥派生的 DID 对不上，签名不采信
    import copy
    forged = copy.deepcopy(p)
    other = {"crv": "P-256", "kty": "EC", "x": "AAAA", "y": "BBBB"}
    forged["signers"][0]["public_key"] = other
    assert verify_remote(forged["events"], forged["head"]["hash"], forged["signers"])["ok"] is False


def test_unsigned_events_only_pass_in_lenient_mode(client):
    w = _world()
    with get_conn() as conn:
        conn.execute("UPDATE world_events SET signature=NULL, did=NULL WHERE world_id=?", (w,))
        conn.commit()
        p = export_chain(conn, w, 0, 100)
    assert verify_remote(p["events"], p["head"]["hash"], p["signers"])["ok"] is True
    r = verify_remote(p["events"], p["head"]["hash"], p["signers"], strict=True)
    assert r["ok"] is False and r["error"] == "unsigned_event"


def test_attest_backfills_old_rows(client):
    w = _world()
    with get_conn() as conn:
        conn.execute("UPDATE world_events SET signature=NULL, did=NULL WHERE world_id=?", (w,))
        conn.commit()
        rep = attest_unsigned(conn, w)
        conn.commit()
        assert rep["attested"] == 2 and rep["did"] == node_identity.node_did()
        v = verify_chain(conn, w)
        assert v["ok"] is True and v["unsigned"] == 0 and v["signed"] == 2


def test_body_still_canonical_with_signature(client):
    """签名不参与哈希：加签名前后 hash 必须一致。"""
    w = _world()
    with get_conn() as conn:
        row = conn.execute("SELECT body_json, hash, seq FROM world_events WHERE world_id=? ORDER BY seq LIMIT 1",
                           (w,)).fetchone()
        body = json.loads(row["body_json"])
        assert row["body_json"] == canonical_body(w, row["seq"], body["event_type"],
                                                  body["payload"], body["actor"], body["ts"])
        assert event_hash("0" * 64, row["body_json"]) == row["hash"]


def test_node_info_exposes_did(client):
    r = client.get("/node/info")
    assert r.status_code == 200
    assert r.json()["did"] == node_identity.node_did()
