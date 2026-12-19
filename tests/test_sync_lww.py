"""P2-2：LWW 冲突合并。"""
from app.db import get_conn
from app.sync_lww import apply_remote, enqueue


def test_remote_wins_with_higher_clock():
    enqueue("files", 7, {"title": "local"}, origin_node="nodeA", lamport_clock=1)
    res = apply_remote({"table_name": "files", "pk": 7, "payload": {"title": "remote"},
                        "lamport_clock": 9, "origin_node": "nodeB"}, local_value={"title": "local"})
    assert res["winner"] == "remote"
    with get_conn() as conn:
        row = conn.execute("SELECT winner FROM sync_conflicts WHERE entity_type='files' AND entity_id=7 "
                           "ORDER BY id DESC LIMIT 1").fetchone()
    assert row["winner"] == "remote"


def test_local_wins_with_higher_clock():
    enqueue("files", 8, {"title": "local-2"}, origin_node="nodeA", lamport_clock=20)
    res = apply_remote({"table_name": "files", "pk": 8, "payload": {"title": "old"},
                        "lamport_clock": 3, "origin_node": "nodeC"}, local_value={"title": "local-2"})
    assert res["winner"] == "local"
