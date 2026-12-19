"""P6-5 可验证世界账本：可重算、防篡改、分叉可检测、可跨节点校验。"""
import json

from app.db import get_conn
from app.ledger import (GENESIS, canonical_body, detect_forks, event_hash,
                        export_chain, verify_chain, verify_remote)


_SEQ = {"n": 0}


def _world(name=None):
    _SEQ["n"] += 1
    name = name or f"ledger_case_{_SEQ['n']}"
    from app.worlds_api import _emit_event
    with get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO worlds(world_id, tenant_id, name, manifest_hash, visibility) "
            "VALUES (?, 'default', ?, 'h', 'private')", (name, name))
        _emit_event(conn, name, "world_created", {"name": name}, 0)
        _emit_event(conn, name, "file_added", {"file_id": 1}, 0)
        _emit_event(conn, name, "file_added", {"file_id": 2}, 0)
        conn.commit()
    return name


def test_chain_verifies_and_is_recomputable(client):
    w = _world()
    with get_conn() as conn:
        v = verify_chain(conn, w)
        assert v["ok"] is True, v
        assert v["count"] == 3
        # 每一行都能用 body_json 独立复算
        rows = conn.execute(
            "SELECT hash, prev_hash, body_json, seq FROM world_events WHERE world_id=? ORDER BY seq",
            (w,)).fetchall()
        prev = GENESIS
        for i, r in enumerate(rows, start=1):
            assert r["seq"] == i and r["prev_hash"] == prev
            assert event_hash(prev, r["body_json"]) == r["hash"]
            prev = r["hash"]
        assert v["head_hash"] == prev
        assert detect_forks(conn, w) == []


def test_body_json_matches_stored_columns(client):
    w = _world()
    with get_conn() as conn:
        row = conn.execute("SELECT body_json FROM world_events WHERE world_id=? ORDER BY seq DESC LIMIT 1",
                           (w,)).fetchone()
        body = json.loads(row["body_json"])
        assert body["event_type"] == "file_added" and body["payload"] == {"file_id": 2}
        # 规范体必须与 canonical_body 的输出逐字节一致
        assert row["body_json"] == canonical_body(w, body["seq"], body["event_type"],
                                                  body["payload"], body["actor"], body["ts"])


def test_payload_tamper_detected(client):
    w = _world()
    with get_conn() as conn:
        conn.execute("UPDATE world_events SET payload_json='{\"file_id\":99}' "
                     "WHERE world_id=? AND seq=2", (w,))
        conn.commit()
        v = verify_chain(conn, w)
        assert v["ok"] is False and v["error"] == "body_column_mismatch"


def test_body_tamper_detected(client):
    w = _world()
    with get_conn() as conn:
        conn.execute("UPDATE world_events SET body_json=REPLACE(body_json,'file_added','world_deleted') "
                     "WHERE world_id=? AND seq=3", (w,))
        conn.commit()
        v = verify_chain(conn, w)
        assert v["ok"] is False and v["error"] in ("hash_mismatch", "body_column_mismatch")


def test_fork_detection_duplicate_seq(client):
    w = _world()
    with get_conn() as conn:
        row = dict(conn.execute("SELECT * FROM world_events WHERE world_id=? AND seq=3", (w,)).fetchone())
        conn.execute(
            "INSERT INTO world_events(world_id, event_type, payload_json, actor, hash, prev_hash, "
            "seq, body_json, chain_version) VALUES (?,?,?,?,?,?,?,?,2)",
            (w, row["event_type"], row["payload_json"], row["actor"], "f" * 64,
             row["prev_hash"], 3, row["body_json"]))
        conn.commit()
        forks = detect_forks(conn, w)
        assert any(f["kind"] == "duplicate_seq" and f["seq"] == 3 for f in forks)


def test_export_and_remote_verify(client):
    w = _world()
    with get_conn() as conn:
        payload = export_chain(conn, w, 0, 100)
    assert payload["head"]["seq"] == 3
    assert verify_remote(payload["events"], payload["head"]["hash"])["ok"] is True
    # 改一条事件再本地重算 → 必须失败（不采信对方自报结论）
    bad = [dict(e) for e in payload["events"]]
    bad[1]["body_json"] = bad[1]["body_json"].replace("file_added", "file_removed")
    assert verify_remote(bad, payload["head"]["hash"])["ok"] is False


def test_incremental_export(client):
    w = _world()
    with get_conn() as conn:
        tail = export_chain(conn, w, 2, 100)
    assert [e["seq"] for e in tail["events"]] == [3]
    assert verify_remote(tail["events"])["count"] == 1  # 单段 seq 从 1 起才会 ok，这里只验条数


def test_ledger_api_requires_membership(client):
    from app.worlds_api import _emit_event
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO worlds(world_id, tenant_id, name, manifest_hash, visibility) "
                     "VALUES ('w_private_other','t_other','x','h','private')")
        _emit_event(conn, "w_private_other", "world_created", {}, 0)
        conn.commit()
    r = client.get("/api/worlds/w_private_other/ledger")
    assert r.status_code == 403
    # 同租户可读
    r = client.get("/api/worlds/w_private_other/ledger", headers={"X-Tenant-Id": "t_other"})
    assert r.status_code == 200 and r.json()["ok"] is True


def test_node_endpoints_serve_chain(client):
    w = _world()
    r = client.get(f"/node/world/{w}/events?since_seq=0")
    assert r.status_code == 200
    body = r.json()
    assert body["head"]["seq"] == 3 and len(body["events"]) == 3
    r = client.get(f"/node/world/{w}/verify")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["forks"] == []
    assert client.get("/node/world/nope/verify").status_code == 404
