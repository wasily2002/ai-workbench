"""DHT API（阶段 C）：节点 announce / 列表 / 最近 / 清理。

本机 announce 后，若配置了 `NEIGHBOR_NODES`，会通过 `app.relay.forward_dht_announce`
把 (world_id, manifest_hash, endpoint) 广播给邻居；入站由 `/api/relay/dht_announce` 接收。
"""
from fastapi import APIRouter, HTTPException

from app import dht_p2p

router = APIRouter()


@router.post("/api/dht/announce")
def announce(body: dict):
    node_id = body.get("node_id")
    endpoint = body.get("endpoint")
    if not node_id or not endpoint:
        raise HTTPException(400, "node_id_and_endpoint_required")
    res = dht_p2p.announce_node(node_id, endpoint, body.get("capability") or {})
    forwarded = None
    world_id = body.get("world_id")
    if world_id:
        try:
            from app.relay import forward_dht_announce
            forwarded = forward_dht_announce(world_id, body.get("manifest_hash", ""), endpoint)
        except Exception:
            forwarded = {"error": "relay_unavailable"}
    return {**res, "forwarded": forwarded}


@router.get("/api/dht/nodes")
def nodes(limit: int = 200):
    return dht_p2p.list_nodes(limit)


@router.get("/api/dht/nearest")
def nearest(target: str, k: int = 8):
    return dht_p2p.find_nearest(target, k)


@router.post("/api/dht/gc")
def gc(body: dict | None = None):
    return dht_p2p.gc(int((body or {}).get("ttl_seconds", 3600)))
