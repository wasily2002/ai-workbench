"""HLC（混合逻辑时钟）LWW 同步：覆盖写语义（文档内容、配置、名称等）。

与 `app/sync_lww.py` 的分工：
- `sync_lww.py` 走 lamport_clock + sync_queue，服务既有增量同步与冲突备查（已上线，勿动）；
- 本模块走 HLC（`{physical_ms}-{logical}-{node_id}`）+ `lww_state` 单行表，
  用于"最后写者胜"的实体级覆盖，不产生冲突记录，只比 HLC。
集合类（标签/成员）不要用这里，走 `app/crdt_sync.py`（OR-Set）。
"""
import json
import time

from app.config import settings
from app.db import get_conn

NODE_ID = settings.WORKBENCH_NODE_ID or "local"


def hlc_now(prev: str = "") -> str:
    phys = int(time.time() * 1000)
    logical = 0
    if prev:
        try:
            p_phys, p_log, _ = prev.split("-", 2)
            p_phys, p_log = int(p_phys), int(p_log)
            if phys <= p_phys:
                phys = p_phys
                logical = p_log + 1
        except Exception:
            pass
    return f"{phys}-{logical}-{NODE_ID}"


def hlc_compare(a: str, b: str) -> int:
    def _parse(s):
        try:
            p, l, n = s.split("-", 2)
            return (int(p), int(l), n)
        except Exception:
            return (0, 0, "")

    pa, pb = _parse(a), _parse(b)
    return -1 if pa < pb else (1 if pa > pb else 0)


def _row(conn, collection: str, item: str):
    return conn.execute(
        "SELECT value_json, hlc, node_id FROM lww_state WHERE collection=? AND item=?",
        (collection, item)).fetchone()


def get(collection: str, item: str):
    with get_conn() as conn:
        r = _row(conn, collection, item)
    if not r:
        return None
    try:
        return {"value": json.loads(r["value_json"]), "hlc": r["hlc"], "node_id": r["node_id"]}
    except Exception:
        return {"value": None, "hlc": r["hlc"], "node_id": r["node_id"]}


def put(collection: str, item: str, value, remote_hlc: str = "") -> dict:
    with get_conn() as conn:
        existing = _row(conn, collection, item)
        local_hlc = existing["hlc"] if existing else ""
        if remote_hlc and local_hlc and hlc_compare(remote_hlc, local_hlc) <= 0:
            return {"ok": False, "reason": "stale_hlc", "local_hlc": local_hlc}
        new_hlc = remote_hlc or hlc_now(local_hlc)
        conn.execute(
            """INSERT INTO lww_state(collection, item, value_json, hlc, node_id, updated_at)
               VALUES (?,?,?,?,?,datetime('now'))
               ON CONFLICT(collection, item) DO UPDATE SET
                 value_json=excluded.value_json,
                 hlc=excluded.hlc,
                 node_id=excluded.node_id,
                 updated_at=datetime('now')""",
            (collection, item, json.dumps(value, ensure_ascii=False), new_hlc, NODE_ID))
        conn.commit()
    return {"ok": True, "hlc": new_hlc}


def merge(collection: str, item: str, remote_value, remote_hlc: str) -> dict:
    return put(collection, item, remote_value, remote_hlc=remote_hlc)


def export_state(collection: str):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT item, value_json, hlc, node_id FROM lww_state WHERE collection=?",
            (collection,)).fetchall()
    out = []
    for r in rows:
        try:
            v = json.loads(r["value_json"])
        except Exception:
            v = None
        out.append({"item": r["item"], "value": v, "hlc": r["hlc"], "node_id": r["node_id"]})
    return out


def sync_from_remote(collection: str, remote_items: list) -> dict:
    applied = skipped = 0
    for it in remote_items or []:
        res = merge(collection, it["item"], it.get("value"), it.get("hlc", ""))
        applied += 1 if res.get("ok") else 0
        skipped += 0 if res.get("ok") else 1
    return {"applied": applied, "skipped": skipped}
