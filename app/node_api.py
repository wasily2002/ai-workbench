"""P6-3 节点契约：/node/info · /node/peers · /node/fetch?cid= · /node/announce

去中心化组网的最小公约数——任何实现只要提供这四个接口，就能被别的节点当成邻居：
- 自我介绍（能力、协议版本、存量规模）；
- 邻居列表（谁在线、上次心跳）；
- 按内容寻址取 blob（sha256，天然去重、可校验）；
- 主动 announce 自己，顺带把世界公告转发给邻居。

鉴权沿用全局中间件：设置了 WORKBENCH_API_TOKEN 时，节点间调用需带
`X-LAN-Token` 或 `Authorization: Bearer <token>`（节点身份另见 docs/NODE_API.md）。

契约文档：docs/NODE_API.md
"""
import hashlib
import os
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app import dht_p2p
from app.ledger import detect_forks, export_chain, verify_chain
from app.node_auth import node_guard
from app.db import DB_PATH, get_conn, migration_status

router = APIRouter()


def _node_did() -> str | None:
    """本节点身份；密钥不可用时不暴露，不影响节点契约其他部分。"""
    try:
        from app import node_identity
        return node_identity.node_did()
    except Exception:
        return None

PROTOCOL = "wb-node/1"
STARTED_AT = datetime.now(timezone.utc).isoformat(timespec="seconds")
CID_RE = re.compile(r"^[0-9a-f]{64}$")


def _blob_path(cid: str) -> str:
    """与 importer 的落盘规则保持一致：<workspace>/blobs/<sha256>。"""
    return os.path.join(os.path.dirname(DB_PATH), "..", "blobs", cid)


def _counts(conn) -> dict:
    def one(sql, default=0):
        try:
            return int(conn.execute(sql).fetchone()[0] or 0)
        except Exception:
            return default

    return {
        "worlds": one("SELECT COUNT(*) FROM worlds"),
        "files": one("SELECT COUNT(*) FROM files WHERE deleted_at IS NULL"),
        "chunks": one("SELECT COUNT(*) FROM chunks"),
        "blobs": one("SELECT COUNT(*) FROM blobs"),
        "blob_bytes": one("SELECT COALESCE(SUM(size), 0) FROM blobs"),
    }


@router.get("/node/info")
def node_info(request: Request, auth: dict = Depends(node_guard)):
    """节点自述：ID、协议版本、能力、存量规模、迁移状态。"""
    with get_conn() as conn:
        counts = _counts(conn)
    st = migration_status()
    base = str(request.base_url).rstrip("/")
    return {
        "protocol": PROTOCOL,
        "node_id": os.getenv("WORKBENCH_NODE_ID", "local"),
        "did": _node_did(),
        "started_at": STARTED_AT,
        "endpoint": base,
        "capabilities": ["node/info", "node/peers", "node/fetch", "node/announce",
                         "node/world/events", "node/world/verify",
                         "dht", "hud/overview"],
        "counts": counts,
        "schema": {"applied": len(st["applied"]),
                   "max_version": st["applied"][-1] if st["applied"] else None,
                   "pending": st["pending"]},
        "limits": {"fetch_max_bytes": 512 * 1024 * 1024, "list_limit": 200},
        "auth_mode": auth.get("mode"),
    }


@router.get("/node/peers")
def node_peers(limit: int = Query(200, ge=1, le=500), auth: dict = Depends(node_guard)):
    """邻居列表：DHT 里登记过的节点 + 本进程配置的 NEIGHBOR_NODES（去重）。"""
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT node_id, endpoint, status, last_seen, capability_json FROM dht_nodes "
            "ORDER BY last_seen DESC LIMIT ?", (limit,)).fetchall()]
    known = {r["node_id"] for r in rows}
    for ep in [e.strip().rstrip("/") for e in os.getenv("NEIGHBOR_NODES", "").split(",") if e.strip()]:
        node_id = "cfg_" + hashlib.sha256(ep.encode()).hexdigest()[:10]
        if node_id not in known:
            rows.append({"node_id": node_id, "endpoint": ep, "status": "configured",
                         "last_seen": None, "capability_json": None})
    return {"protocol": PROTOCOL, "self": os.getenv("WORKBENCH_NODE_ID", "local"), "peers": rows}


@router.post("/node/announce")
def node_announce(body: dict, auth: dict = Depends(node_guard)):
    """对方向我登记：等价 /api/dht/announce，另附世界公告转发（可选）。"""
    node_id = (body.get("node_id") or "").strip()
    endpoint = (body.get("endpoint") or "").strip().rstrip("/")
    if not node_id or not endpoint:
        raise HTTPException(400, "node_id_and_endpoint_required")
    if not endpoint.startswith(("http://", "https://")):
        raise HTTPException(400, "endpoint_must_be_http")
    res = dht_p2p.announce_node(node_id, endpoint, body.get("capability") or {})
    forwarded = None
    world_id = body.get("world_id")
    if world_id:
        try:
            from app.relay import forward_dht_announce
            forwarded = forward_dht_announce(world_id, body.get("manifest_hash", ""), endpoint)
        except Exception:
            forwarded = {"error": "relay_unavailable"}
    return {"protocol": PROTOCOL, "auth_mode": auth.get("mode"), **res, "forwarded": forwarded}


@router.get("/node/fetch")
def node_fetch(cid: str, request: Request, auth: dict = Depends(node_guard)):
    """按内容地址取 blob。cid = sha256(内容)，取回后可自校验。"""
    cid = (cid or "").lower()
    if not CID_RE.match(cid):
        raise HTTPException(400, "cid_must_be_sha256_hex")
    with get_conn() as conn:
        row = conn.execute("SELECT sha256, size, mime FROM blobs WHERE sha256=?", (cid,)).fetchone()
    if not row:
        raise HTTPException(404, "cid_not_found")
    path = os.path.abspath(_blob_path(cid))
    if not os.path.isfile(path):
        # 元数据在、文件丢了：明确报不一致，别返回空文件
        raise HTTPException(410, "blob_file_missing")
    size = os.path.getsize(path)
    if size != int(row["size"]):
        raise HTTPException(409, "blob_size_mismatch")
    origin = request.headers.get("origin")
    headers = {"ETag": f'"{cid}"', "X-Content-SHA256": cid, "Cache-Control": "public, max-age=31536000, immutable"}
    if origin:
        headers["Access-Control-Allow-Origin"] = origin
    return FileResponse(path, media_type=row["mime"] or "application/octet-stream",
                        headers=headers, filename=None)


# ---------------- P6-5 可验证世界账本 ----------------

@router.get("/node/world/{world_id}/events")
def node_world_events(world_id: str, since_seq: int = Query(0, ge=0),
                      limit: int = Query(200, ge=1, le=1000),
                      auth: dict = Depends(node_guard)):
    """导出事件链：带 body_json，对端可自行重算 hash，不必信这里。"""
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM worlds WHERE world_id=?", (world_id,)).fetchone():
            raise HTTPException(404, "world_not_found")
        payload = export_chain(conn, world_id, since_seq, limit)
    payload["auth_mode"] = auth.get("mode")
    return payload


@router.get("/node/world/{world_id}/verify")
def node_world_verify(world_id: str, auth: dict = Depends(node_guard)):
    """本地校验结论，仅供参考；调用方应自己重算。"""
    with get_conn() as conn:
        if not conn.execute("SELECT 1 FROM worlds WHERE world_id=?", (world_id,)).fetchone():
            raise HTTPException(404, "world_not_found")
        v = verify_chain(conn, world_id)
        forks = detect_forks(conn, world_id)
    return {**v, "forks": forks, "ok": bool(v["ok"]) and not forks, "auth_mode": auth.get("mode")}
