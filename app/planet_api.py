"""星球容量预算 API（R205）。

约束语义：
- 只能改「自己的星球」的外观 —— 写接口要过 world owner 校验；
- 尺寸/网格按真实单位算，提交前必须过 `planet_budget.evaluate`，**超出本机能力直接 409**，
  不做「先存下来再想办法」；
- 扩容只能靠真实容量源：云扩展包（沙箱记账，30 天有效）或联邦节点（未验证打折计入）。
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query, Request

from app import planet_budget as pb
from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()


def _uid(request: Request) -> int:
    if request is None:
        return 0
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        uid = resolve_user(auth.split(" ", 1)[1].strip())
        if uid:
            return uid
    xid = request.headers.get("x-user-id", "")
    if xid:
        try:
            return int(xid)
        except Exception:
            pass
    return 0


def _guard_owner(conn, world_id: str, uid: int) -> None:
    """只能动自己的星球：有 owner 记录时必须本人；匿名环境（无 owner）放行。"""
    owner = pb.world_owner(conn, world_id)
    if owner and uid and owner != uid:
        raise HTTPException(403, "not_your_planet")
    if owner and not uid:
        raise HTTPException(401, "login_required")


def _resolve_world(conn, world_id: str | None, uid: int) -> str:
    if world_id:
        return world_id
    from app import world_library
    wid = world_library.ensure_default_library(conn, "default", uid or None)
    conn.commit()
    if not wid:
        raise HTTPException(404, "no_default_planet")
    return wid


def _capacity_payload(conn, world_id: str) -> dict:
    caps = pb.capacity(conn)
    choices = []
    for c in pb.CELL_CHOICES:
        cem = pb.ceilings(caps, c)
        choices.append({"cell_m": c,
                        "max_radius_m": round(cem["max_radius_m"], 1),
                        "max_radius_km": round(cem["max_radius_km"], 2),
                        "binding": cem["binding"]})
    return {
        "world_id": world_id,
        "capacity": {
            "storage_bytes": int(caps["storage_bytes"]),
            "storage_gb": round(caps["storage_gb"], 2),
            "compute_cells_per_sec": round(caps["compute_cells_per_sec"], 0),
            "uplink_mbps": round(caps["uplink_mbps"], 1),
            "local_only": {k: (round(v, 0) if k != "uplink_mbps" else round(v, 1))
                           for k, v in caps["local_only"].items()},
        },
        "local": caps["local"],
        "sources": caps["sources"],
        "choices": choices,
        "packs": [dict(pack=name, **meta) for name, meta in pb.PACKS.items()],
        "model": {
            "view_distance_m": pb.VIEW_DISTANCE_M,
            "sim_period_s": pb.SIM_PERIOD_S,
            "stream_speed_mps": pb.STREAM_SPEED_MPS,
            "bytes_per_cell": pb.BYTES_PER_CELL,
            "pyramid": round(pb.PYRAMID, 3),
            "disk_reserve": pb.DISK_RESERVE,
            "compute_headroom": pb.COMPUTE_HEADROOM,
            "change_ratio": pb.CHANGE_RATIO,
            "served_visitors": pb.SERVED_VISITORS,
        },
    }


@router.get("/api/planet/capacity")
def planet_capacity(request: Request, world_id: str = Query(None), refresh: int = 0):
    uid = _uid(request)
    with get_conn() as conn:
        wid = _resolve_world(conn, world_id, uid)
        if refresh:
            pb.measure_local(force=True)
        data = _capacity_payload(conn, wid)
        pb.snapshot(conn, pb.capacity(conn))
    return data


@router.get("/api/planet/packs")
def planet_packs():
    return {"items": [dict(pack=name, **meta) for name, meta in pb.PACKS.items()]}


@router.get("/api/planet/spec")
def planet_get_spec(request: Request, world_id: str = Query(None)):
    uid = _uid(request)
    with get_conn() as conn:
        wid = _resolve_world(conn, world_id, uid)
        spec = pb.get_spec(conn, wid)
        caps = pb.capacity(conn)
        ev = pb.evaluate(spec["radius_m"], spec["cell_m"], caps)
    return {"spec": spec, "eval": ev,
            "capacity": {"storage_bytes": int(caps["storage_bytes"]),
                         "compute_cells_per_sec": round(caps["compute_cells_per_sec"], 0),
                         "uplink_mbps": round(caps["uplink_mbps"], 1)},
            "remedy": pb.remedy(ev)}


@router.post("/api/planet/preview")
def planet_preview(body: dict, request: Request):
    """只算不存：滑杆拖动时实时判「尺寸对不对」。"""
    uid = _uid(request)
    with get_conn() as conn:
        wid = _resolve_world(conn, body.get("world_id"), uid)
        caps = pb.capacity(conn)
        try:
            radius = float(body.get("radius_m") or 0)
            cell = float(body.get("cell_m") or 1000.0)
        except Exception:
            raise HTTPException(400, "bad_radius_or_cell")
        if radius < pb.MIN_RADIUS_M:
            raise HTTPException(400, "radius_too_small")
        if cell not in pb.CELL_CHOICES:
            raise HTTPException(400, "bad_cell_m")
        ev = pb.evaluate(radius, cell, caps)
    return {"world_id": wid, "eval": ev, "remedy": pb.remedy(ev),
            "suggest": pb.suggest_packs(ev["dims"]) if ev["failing"] else []}


@router.post("/api/planet/spec")
def planet_save_spec(body: dict, request: Request):
    """保存外观与尺寸：超出能力 → 409（带上缺口），不落库。"""
    uid = _uid(request)
    if body.get("confirm") is not True:
        raise HTTPException(400, "confirm_required")
    with get_conn() as conn:
        wid = _resolve_world(conn, body.get("world_id"), uid)
        _guard_owner(conn, wid, uid)
        caps = pb.capacity(conn)
        try:
            radius = float(body.get("radius_m") or 0)
            cell = float(body.get("cell_m") or 1000.0)
        except Exception:
            raise HTTPException(400, "bad_radius_or_cell")
        if radius < pb.MIN_RADIUS_M or radius > pb.MAX_RADIUS_M:
            raise HTTPException(400, "radius_out_of_range")
        if cell not in pb.CELL_CHOICES:
            raise HTTPException(400, "bad_cell_m")
        ev = pb.evaluate(radius, cell, caps)
        if not ev["ok"]:
            raise HTTPException(409, {
                "error": "exceeds_local_capacity",
                "failing": ev["failing"],
                "dims": {k: {"label": ev["dims"][k]["label"],
                             "need": ev["dims"][k]["need"], "cap": ev["dims"][k]["cap"],
                             "unit": ev["dims"][k]["unit"],
                             "ratio": ev["dims"][k]["ratio"],
                             "shortfall": ev["dims"][k]["shortfall"]}
                         for k in ev["failing"]},
                "max_radius_m": ev["max_radius_m"],
                "remedy": pb.remedy(ev),
            })
        spec = pb.save_spec(conn, wid, radius, cell, body.get("appearance") or {}, uid)
        try:
            conn.execute("INSERT INTO planet_capacity_snapshots(local_json,total_json) VALUES(?,?)",
                         (json.dumps({"kind": "spec_saved", "world_id": wid}, ensure_ascii=False),
                          json.dumps({"radius_m": radius, "cell_m": cell}, ensure_ascii=False)))
            conn.commit()
        except Exception:
            pass
    return {"saved": True, "spec": spec, "eval": ev}


@router.post("/api/planet/sources")
def planet_add_source(body: dict, request: Request):
    """接入真实容量源：云主机 / 联邦节点。必须 confirm。"""
    uid = _uid(request)
    if body.get("confirm") is not True:
        raise HTTPException(400, "confirm_required")
    kind = str(body.get("kind") or "node")
    if kind not in ("node", "cloud"):
        raise HTTPException(400, "bad_kind")
    try:
        storage_gb = float(body.get("storage_gb") or 0)
        cells = float(body.get("cells_per_sec") or 0)
        uplink = float(body.get("uplink_mbps") or 0)
        avail = float(body.get("availability") or 0.6)
    except Exception:
        raise HTTPException(400, "bad_numbers")
    endpoint = str(body.get("endpoint") or "").strip()
    if storage_gb <= 0 and cells <= 0 and uplink <= 0 and not endpoint:
        raise HTTPException(400, "nothing_to_contribute")
    if storage_gb > 100000 or cells > 1e10 or uplink > 100000:
        raise HTTPException(400, "implausible_capacity")
    avail = max(0.05, min(1.0, avail))
    verified = 1 if body.get("verified") is True else 0
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO planet_capacity_sources(kind,name,node_id,endpoint,storage_bytes,
                 cells_per_sec,uplink_mbps,availability,verified,added_by)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (kind, str(body.get("name") or body.get("node_id") or kind),
             str(body.get("node_id") or ""), str(body.get("endpoint") or ""),
             storage_gb * 1024 ** 3, cells, uplink, avail, verified, str(uid)))
        conn.commit()
        sid = conn.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]
        caps = pb.capacity(conn)
    return {"added": True, "source_id": sid,
            "effective": {"storage_gb": round(caps["storage_gb"], 2),
                          "compute_cells_per_sec": round(caps["compute_cells_per_sec"], 0),
                          "uplink_mbps": round(caps["uplink_mbps"], 1)}}


@router.delete("/api/planet/sources/{source_id}")
def planet_drop_source(source_id: int, request: Request, confirm: int = 0):
    uid = _uid(request)
    if not confirm:
        raise HTTPException(400, "confirm_required")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM planet_capacity_sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(404, "source_not_found")
        conn.execute("DELETE FROM planet_capacity_sources WHERE id=?", (source_id,))
        conn.commit()
        caps = pb.capacity(conn)
    return {"removed": source_id,
            "effective": {"storage_gb": round(caps["storage_gb"], 2),
                          "compute_cells_per_sec": round(caps["compute_cells_per_sec"], 0),
                          "uplink_mbps": round(caps["uplink_mbps"], 1)}}


@router.post("/api/planet/purchase")
def planet_purchase(body: dict, request: Request):
    """购买云扩展包（沙箱记账，不接真实支付通道；真实扣款需接支付通道后替换）。"""
    uid = _uid(request)
    if body.get("confirm") is not True:
        raise HTTPException(400, "confirm_required")
    pack = str(body.get("pack") or "")
    meta = pb.PACKS.get(pack)
    if not meta:
        raise HTTPException(404, "unknown_pack")
    try:
        count = int(body.get("count") or 1)
    except Exception:
        count = 1
    count = max(1, min(count, 50))
    days = int(meta.get("days") or 30)
    expires = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
    total = int(meta["price_cents"]) * count
    with get_conn() as conn:
        for _ in range(count):
            conn.execute(
                """INSERT INTO planet_capacity_sources(kind,name,storage_bytes,cells_per_sec,
                     uplink_mbps,availability,verified,pack,price_cents,expires_at,added_by)
                   VALUES('cloud',?,?,?,?,1.0,1,?,?,?,?)""",
                (meta["name"], float(meta["storage_bytes"]), float(meta["cells_per_sec"]),
                 float(meta["uplink_mbps"]), pack, int(meta["price_cents"]), expires, str(uid)))
        conn.commit()
        caps = pb.capacity(conn)
    return {"purchased": True, "pack": pack, "count": count,
            "price_cents": total, "expires_at": expires, "sandbox": True,
            "effective": {"storage_gb": round(caps["storage_gb"], 2),
                          "compute_cells_per_sec": round(caps["compute_cells_per_sec"], 0),
                          "uplink_mbps": round(caps["uplink_mbps"], 1)}}


@router.get("/api/planet/ceiling")
def planet_ceiling(request: Request, cell_m: float = Query(1000.0), world_id: str = Query(None)):
    uid = _uid(request)
    with get_conn() as conn:
        _resolve_world(conn, world_id, uid)
        caps = pb.capacity(conn)
    if cell_m not in pb.CELL_CHOICES:
        raise HTTPException(400, "bad_cell_m")
    return pb.ceilings(caps, cell_m)


# ---------------------------------------------------------------- 真实测速与节点握手（R206）

@router.get("/api/planet/attest")
def planet_attest(request: Request, nonce: str = Query(""), ts: str = Query(""),
                  node_id: str = Query("")):
    """本机作为联邦节点应答对端：用自己**实测**的容量 + 共享密钥签名。
    对端拿这份应答验证 nonce 回显、签名、时间新鲜度，通过才按已验证计入。"""
    if not nonce or not ts:
        raise HTTPException(400, "nonce_and_ts_required")
    nid = node_id or os.environ.get("WB_PLANET_NODE_ID") or ("wb-" + str(int(time.time()))[-6:])
    return pb.local_attestation(nid, nonce, ts)


@router.post("/api/planet/upstream-probe")
async def planet_upstream_probe(request: Request):
    """接收测速上传：读掉字节、统计，返回字节数与耗时（对端用这个测自己的上行）。"""
    import time as _t
    n = 0
    t0 = _t.perf_counter()
    async for chunk in request.stream():
        n += len(chunk)
    ms = round((_t.perf_counter() - t0) * 1000.0, 1)
    return {"bytes": n, "ms": ms}


@router.post("/api/planet/uplink/probe")
def planet_uplink_probe(body: dict, request: Request):
    """真测一次上行带宽：mode=local 测本机网络栈上界；mode=remote 向对端真上传。"""
    mode = str(body.get("mode") or "local")
    if mode not in ("local", "remote"):
        raise HTTPException(400, "bad_mode")
    try:
        mb = float(body.get("mb") or 8)
    except Exception:
        mb = 8.0
    endpoint = body.get("endpoint")
    if mode == "remote" and not endpoint:
        raise HTTPException(400, "endpoint_required")
    r = pb.measure_uplink(mode=mode, endpoint=endpoint, mb=mb)
    with get_conn() as conn:
        caps = pb.capacity(conn)
    return {"probe": r, "uplink_mbps": round(caps["uplink_mbps"], 1),
            "local": {"uplink_mbps": caps["local"]["uplink_mbps"],
                      "uplink_source": caps["local"].get("uplink_source")}}


@router.post("/api/planet/sources/{source_id}/verify")
def planet_verify_source(source_id: int, request: Request, confirm: int = 0):
    if not confirm:
        raise HTTPException(400, "confirm_required")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM planet_capacity_sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(404, "source_not_found")
        d = dict(row)
        if d.get("kind") != "node":
            raise HTTPException(400, "only_nodes_can_attest")
        endpoint = (d.get("endpoint") or "").strip()
        if not endpoint:
            raise HTTPException(400, "endpoint_required")
        r = pb.verify_node(endpoint, d.get("node_id") or "")
        if r.get("ok"):
            cap = r["capacity"]
            conn.execute(
                """UPDATE planet_capacity_sources SET verified=1, storage_bytes=?,
                     cells_per_sec=?, uplink_mbps=?, availability=?, verified_at=datetime('now'),
                     last_latency_ms=?, last_error=NULL, attested_json=?
                   WHERE id=?""",
                (cap["storage_bytes"], cap["cells_per_sec"], cap["uplink_mbps"],
                 max(0.3, min(1.0, float((d.get("availability") or 0.6)))), r["latency_ms"],
                 json.dumps(r.get("attest") or {}, ensure_ascii=False), source_id))
        else:
            conn.execute(
                """UPDATE planet_capacity_sources SET verified=0, last_error=?,
                     last_latency_ms=? WHERE id=?""",
                (str(r.get("reason")), r.get("latency_ms"), source_id))
        conn.commit()
        caps = pb.capacity(conn)
    if not r.get("ok"):
        raise HTTPException(503, {"error": "attest_failed", "reason": r.get("reason"),
                                  "latency_ms": r.get("latency_ms"),
                                  "endpoint": r.get("endpoint")})
    return {"verified": True, "source_id": source_id, "latency_ms": r["latency_ms"],
            "capacity": r["capacity"], "attest": r.get("attest"),
            "effective": {"storage_gb": round(caps["storage_gb"], 2),
                          "compute_cells_per_sec": round(caps["compute_cells_per_sec"], 0),
                          "uplink_mbps": round(caps["uplink_mbps"], 1)}}


# ---------------------------------------------------------------- 真租借：写进去 / 读回来（R207）

def _shard_dir():
    from app.config import settings
    p = os.path.join(str(settings.WORKBENCH_WORKSPACE), "planet_shards")
    os.makedirs(p, exist_ok=True)
    return p


def _shard_path(key: str) -> str:
    safe = "".join(c for c in key if c.isalnum() or c in "-_.")
    if not safe or safe != key:
        raise HTTPException(400, "bad_shard_key")
    return os.path.join(_shard_dir(), safe)


@router.put("/api/planet/shard/{key}")
async def planet_shard_put(key: str, request: Request):
    """对端把一片世界数据写到这里。必须带 HMAC 签名（key|sha256(body)），验签通过才落盘。
    返回的 disk_free_bytes 是对端**自己**磁盘的真实剩余空间，用于给容量封顶。"""
    import hashlib
    path = _shard_path(key)
    body = await request.body()
    if not body:
        raise HTTPException(400, "empty_body")
    if len(body) > 64 * 1024 * 1024:
        raise HTTPException(413, "shard_too_large")
    sha = hashlib.sha256(body).hexdigest()
    if request.headers.get("x-planet-sig") != pb.shard_sig(key, sha):
        raise HTTPException(403, "bad_shard_sig")
    t0 = time.perf_counter()
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    import shutil
    free = shutil.disk_usage(_shard_dir()).free
    return {"key": key, "bytes": len(body), "sha256": sha, "ms": ms,
            "disk_free_bytes": free, "disk_path": _shard_dir()}


@router.get("/api/planet/shard/{key}")
def planet_shard_get(key: str, meta: int = 0):
    from fastapi.responses import FileResponse
    path = _shard_path(key)
    if not os.path.isfile(path):
        raise HTTPException(404, "shard_not_found")
    if meta:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
        return {"key": key, "bytes": os.path.getsize(path), "sha256": h.hexdigest()}
    return FileResponse(path, media_type="application/octet-stream")


@router.delete("/api/planet/shard/{key}")
def planet_shard_delete(key: str, request: Request):
    path = _shard_path(key)
    if request.headers.get("x-planet-sig") != pb.shard_sig(key, "delete"):
        raise HTTPException(403, "bad_shard_sig")
    if os.path.isfile(path):
        os.remove(path)
        return {"deleted": True, "key": key}
    return {"deleted": False, "key": key}


@router.post("/api/planet/sources/{source_id}/lease-check")
def planet_lease_check(source_id: int, request: Request, confirm: int = 0,
                       mb: float = Query(8.0)):
    """真租借校验：往对端真写几片随机数据 → 逐片读回比对 sha256 → 删掉。
    通过才算「它真借得出容量」，折扣从 45%（只握手）升到 60%（握手+租借）。"""
    if not confirm:
        raise HTTPException(400, "confirm_required")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM planet_capacity_sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(404, "source_not_found")
        d = dict(row)
        if d.get("kind") != "node":
            raise HTTPException(400, "only_nodes_can_lease")
        endpoint = (d.get("endpoint") or "").strip()
        if not endpoint:
            raise HTTPException(400, "endpoint_required")
        if not d.get("verified"):
            raise HTTPException(409, {"error": "not_verified", "hint": "先握手验证，再租借校验"})
        r = pb.lease_check(endpoint, d.get("node_id") or "", mb=mb)
        if r.get("ok"):
            conn.execute(
                """UPDATE planet_capacity_sources SET lease_ok=1, lease_at=datetime('now'),
                     lease_up_mbps=?, lease_down_mbps=?, leased_bytes=?, lease_free_bytes=?,
                     lease_error=NULL WHERE id=?""",
                (r["up_mbps"], r["down_mbps"], r["bytes"], r["free_bytes"], source_id))
        else:
            conn.execute(
                """UPDATE planet_capacity_sources SET lease_ok=0, lease_at=datetime('now'),
                     lease_error=? WHERE id=?""", (str(r.get("reason")), source_id))
        conn.commit()
        caps = pb.capacity(conn)
    if not r.get("ok"):
        raise HTTPException(503, {"error": "lease_failed", "reason": r.get("reason"),
                                  "endpoint": r.get("endpoint")})
    return {"lease_ok": True, "source_id": source_id, "lease": r,
            "effective": {"storage_gb": round(caps["storage_gb"], 2),
                          "compute_cells_per_sec": round(caps["compute_cells_per_sec"], 0),
                          "uplink_mbps": round(caps["uplink_mbps"], 1)}}
