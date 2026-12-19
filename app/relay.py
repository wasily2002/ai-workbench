"""节点间中继：世界事件 / DHT announce 的转发与入站校验。

保留原有 DHT 查询/announce 路由（`/api/relay/worlds`、`/api/relay/lookup/{id}`、
`/api/relay/announce`），本阶段新增：

- 出站：`forward_world_event()` / `forward_dht_announce()`，目标 = 世界订阅 endpoint
  + `nodes` 表在线节点 + `NEIGHBOR_NODES`；
- 入站：`POST /api/relay/world_event`、`POST /api/relay/dht_announce`，
  用 `X-Node-Id` + `X-Node-Token` 与 `nodes` 表比对（`secrets.compare_digest`）；
- 失败落在 `relay_failures` 表，不阻塞本地主流程。
"""
import json
import logging
import os
import secrets
import urllib.request

from fastapi import APIRouter, Header, HTTPException, Request

from app.db import get_conn
from app.dht import dht_announce, dht_lookup, dht_nearest

router = APIRouter()
logger = logging.getLogger("workbench.relay")

NODE_ID = os.getenv("WORKBENCH_NODE_ID", "local")
NODE_TOKEN = os.getenv("WORKBENCH_NODE_TOKEN", "")
NEIGHBORS = [n.strip().rstrip("/") for n in os.getenv("NEIGHBOR_NODES", "").split(",") if n.strip()]
TIMEOUT = 10


def _headers():
    return {
        "Content-Type": "application/json",
        "X-Node-Id": NODE_ID,
        "X-Node-Token": NODE_TOKEN,
    }


def _post(url: str, payload: dict):
    try:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=_headers())
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return True, r.read().decode("utf-8", errors="replace")[:500]
    except Exception as e:
        return False, str(e)


def _record_failure(target: str, kind: str, error: str):
    try:
        with get_conn() as conn:
            conn.execute("INSERT INTO relay_failures(target, kind, error, node_id) VALUES (?,?,?,?)",
                         (target, kind, error[:500], NODE_ID))
            conn.commit()
    except Exception:
        pass


def forward_world_event(world_id: str, event: dict):
    targets = set(NEIGHBORS)
    with get_conn() as conn:
        for r in conn.execute("SELECT endpoint FROM world_subscriptions WHERE world_id=?",
                              (world_id,)).fetchall():
            if r["endpoint"]:
                targets.add(r["endpoint"].rstrip("/"))
        for r in conn.execute("SELECT endpoint FROM nodes").fetchall():
            if r["endpoint"]:
                targets.add(r["endpoint"].rstrip("/"))
    results = []
    for t in sorted(targets):
        ok, msg = _post(f"{t}/api/relay/world_event", {"world_id": world_id, "event": event})
        if not ok:
            _record_failure(t, "world_event", msg)
        results.append({"target": t, "ok": ok})
    return {"forwarded": len(results), "results": results}


def forward_dht_announce(world_id: str, manifest_hash: str, endpoint: str):
    payload = {"world_id": world_id, "manifest_hash": manifest_hash, "endpoint": endpoint}
    results = []
    for t in NEIGHBORS:
        ok, msg = _post(f"{t}/api/relay/dht_announce", payload)
        if not ok:
            _record_failure(t, "dht_announce", msg)
        results.append({"target": t, "ok": ok})
    return {"forwarded": len(results), "results": results}


def verify_node(node_id: str, token: str) -> bool:
    if not node_id or not token:
        return False
    with get_conn() as conn:
        row = conn.execute("SELECT token FROM nodes WHERE name=?", (node_id,)).fetchone()
        if not row:
            try:
                row = conn.execute("SELECT token FROM nodes WHERE node_id=?", (node_id,)).fetchone()
            except Exception:
                row = None
    if not row:
        return False
    return secrets.compare_digest(row["token"] or "", token)


# ---------------- 原有 DHT 路由 ----------------

@router.get("/api/relay/worlds")
def list_relay():
    return dht_nearest(100)


@router.get("/api/relay/lookup/{world_id}")
def lookup(world_id):
    return dht_lookup(world_id)


@router.post("/api/relay/announce")
def announce(body: dict):
    return dht_announce(body["world_id"], body.get("manifest_hash", ""),
                        body.get("endpoint", ""), int(body.get("ttl", 3600)))


# ---------------- 阶段 A/C：入站中继 ----------------

@router.post("/api/relay/world_event")
async def in_world_event(request: Request,
                         x_node_id: str = Header(None, alias="X-Node-Id"),
                         x_node_token: str = Header(None, alias="X-Node-Token")):
    if not verify_node(x_node_id, x_node_token):
        raise HTTPException(401, "invalid_node_token")
    body = await request.json()
    world_id = body.get("world_id")
    event = body.get("event") or {}
    eid = event.get("id")
    with get_conn() as conn:
        # 去重键改成「同一来源节点 + 原始 hash」，因为本地会重新分配 seq/hash
        remote_hash = event.get("hash") or ""
        if remote_hash and conn.execute(
                "SELECT 1 FROM world_events WHERE world_id=? AND prev_hash=? AND payload_json=? LIMIT 1",
                (world_id, remote_hash, json.dumps(event.get("payload", {}), ensure_ascii=False))).fetchone():
            return {"ok": True, "idempotent": True}
        if eid and conn.execute("SELECT id FROM world_events WHERE id=?", (eid,)).fetchone():
            return {"ok": True, "idempotent": True}
        from app.ledger import append_event
        res = append_event(
            conn, world_id, event.get("event_type", "relayed"),
            {"payload": event.get("payload", {}), "relayed_from": x_node_id,
             "remote_hash": remote_hash, "remote_prev": event.get("prev_hash")},
            event.get("actor"))
        conn.commit()
    return {"ok": True, "seq": res["seq"], "hash": res["hash"]}


@router.post("/api/relay/dht_announce")
async def in_dht_announce(request: Request,
                          x_node_id: str = Header(None, alias="X-Node-Id"),
                          x_node_token: str = Header(None, alias="X-Node-Token")):
    if not verify_node(x_node_id, x_node_token):
        raise HTTPException(401, "invalid_node_token")
    body = await request.json()
    world_id = body["world_id"]
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO universe_worlds(world_id, name, manifest_hash, endpoint, node_id, last_seen)
               VALUES (?,?,?,?,?,datetime('now'))
               ON CONFLICT(world_id) DO UPDATE SET
                 manifest_hash=excluded.manifest_hash,
                 endpoint=excluded.endpoint,
                 node_id=excluded.node_id,
                 last_seen=datetime('now')""",
            (world_id, world_id, body.get("manifest_hash", ""),
             body.get("endpoint", ""), x_node_id))
        conn.commit()
    return {"ok": True}


@router.get("/api/relay/failures")
def failures(limit: int = 100):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM relay_failures ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
