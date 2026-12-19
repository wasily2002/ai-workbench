"""LWW（Last-Write-Wins）同步：解决多端同表冲突。

每条 sync_queue 记录携带 lamport_clock + origin_node + updated_at，
合并时按 (lamport_clock, updated_at, origin_node) 字典序取最大者，落败方写入 sync_conflicts 备查。
"""
import json
from datetime import datetime, timezone

from app.db import get_conn

MERGED_TABLES = {"files", "tags", "collections", "assets", "worlds"}


def _rank(clock, updated_at, origin):
    return (int(clock or 0), updated_at or "", (origin or "").lower())


def enqueue(table_name, pk, payload, origin_node=None, lamport_clock=None, crdt_type="lww"):
    payload_json = json.dumps(payload, ensure_ascii=False)
    with get_conn() as conn:
        if lamport_clock is None:
            row = conn.execute("SELECT COALESCE(MAX(lamport_clock), 0) AS m FROM sync_queue").fetchone()
            lamport_clock = int(row["m"]) + 1
        cur = conn.execute(
            """INSERT INTO sync_queue(table_name, pk, payload, lamport_clock, origin_node, updated_at, crdt_type)
               VALUES (?,?,?,?,?,?,?)""",
            (table_name, pk, payload_json, lamport_clock, origin_node,
             datetime.now(timezone.utc).isoformat(), crdt_type))
        conn.commit()
    return {"id": cur.lastrowid, "lamport_clock": lamport_clock}


def local_state(table_name, pk):
    """本地该实体当前胜出的版本（取队列里 lamport 最大的一条）。"""
    with get_conn() as conn:
        row = conn.execute(
            """SELECT payload, lamport_clock, updated_at, origin_node FROM sync_queue
               WHERE table_name=? AND pk=? ORDER BY lamport_clock DESC, id DESC LIMIT 1""",
            (table_name, pk)).fetchone()
    if not row:
        return None
    return {"payload": json.loads(row["payload"] or "null"),
            "lamport_clock": row["lamport_clock"],
            "updated_at": row["updated_at"], "origin_node": row["origin_node"]}


def merge(table_name, pk, remote_clock, remote_updated_at, remote_origin, remote_payload):
    """按 LWW 规则比较远端与本地，返回 (winner, winner_is_remote)。"""
    local = local_state(table_name, pk)
    if local is None:
        return {"payload": remote_payload, "lamport_clock": remote_clock,
                "updated_at": remote_updated_at, "origin_node": remote_origin}, True
    r_rank = _rank(remote_clock, remote_updated_at, remote_origin)
    l_rank = _rank(local["lamport_clock"], local["updated_at"], local["origin_node"])
    if r_rank >= l_rank:
        return {"payload": remote_payload, "lamport_clock": remote_clock,
                "updated_at": remote_updated_at, "origin_node": remote_origin}, True
    return local, False


def apply_remote(item, local_value=None):
    """应用一条远端变更：胜出版本入队，冲突落库，返回胜方。"""
    table = item.get("table_name")
    pk = item.get("pk")
    remote_payload = item.get("payload")
    if isinstance(remote_payload, str):
        remote_payload = json.loads(remote_payload)
    local = local_state(table, pk)
    if local_value is None and local is not None:
        local_value = local["payload"]

    winner, remote_wins = merge(table, pk, item.get("lamport_clock"),
                                item.get("updated_at"), item.get("origin_node"), remote_payload)
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO sync_conflicts(entity_type, entity_id, local_value, remote_value, winner)
               VALUES (?,?,?,?,?)""",
            (table, pk,
             json.dumps(local_value, ensure_ascii=False) if local_value is not None else None,
             json.dumps(remote_payload, ensure_ascii=False),
             "remote" if remote_wins else "local"))
        conn.execute(
            """INSERT INTO sync_queue(table_name, pk, payload, lamport_clock, origin_node, updated_at, crdt_type)
               VALUES (?,?,?,?,?,?,?)""",
            (table, pk, json.dumps(winner["payload"], ensure_ascii=False), winner["lamport_clock"],
             winner["origin_node"], winner["updated_at"], item.get("crdt_type") or "lww"))
        conn.commit()
    return {"table": table, "pk": pk, "winner": "remote" if remote_wins else "local",
            "value": winner["payload"]}


def conflicts(table_name=None, limit=100):
    sql = "SELECT * FROM sync_conflicts"
    params = []
    if table_name:
        sql += " WHERE entity_type=?"
        params.append(table_name)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


# 阶段 A（v2.0）：HLC 覆盖写语义实现在 app/hlc_sync.py，这里以 hlc_ 前缀转出，
# 避免与本模块既有的 lamport `merge(table_name, pk, ...)` 同名冲突。
from app.hlc_sync import (  # noqa: E402
    hlc_now, hlc_compare,
    get as hlc_get, put as hlc_put, merge as hlc_merge,
    export_state as hlc_export_state, sync_from_remote as hlc_sync_from_remote,
)
