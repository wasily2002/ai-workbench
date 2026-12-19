"""驾驶舱值班面板（只读聚合）。

一个请求把值班要看的东西凑齐：
- node：本节点进程/库/占用；
- totals + worlds：每个世界多少文件、占多少字节（走 world_file_refs + 当前版本 size）；
- peers：DHT 邻居状态 + 主动探活 RTT（缓存 20s，失败不抛）；
- migrations：最近迁移耗时（064 起的 migration_runs；旧库回落到 schema_migrations.applied_at）；
- schema：已应用数 / 最大版本 / 待执行。

约定：不加新权限，沿用 `/api/worlds` 的租户口径（X-Tenant-Id，缺省 default）。
"""
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi import APIRouter, Request

from app.db import DB_PATH, get_conn, migration_status
from app.ledger import detect_forks, verify_chain

router = APIRouter()

STARTED_AT = time.time()
_PROBE_CACHE = {}
_PROBE_TTL = 20.0
_PROBE_TIMEOUT = 0.6


def _tenant(request: Request) -> str:
    return (request.headers.get("x-tenant-id") or "default").strip() or "default"


def _age_seconds(ts: str) -> int | None:
    """dht_nodes.last_seen 存的是 SQLite 的 UTC 'YYYY-MM-DD HH:MM:SS'。"""
    if not ts:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(ts[:19], fmt).replace(tzinfo=timezone.utc)
            return max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
        except ValueError:
            continue
    return None


def _probe(endpoint: str):
    """探活一次：成功返回 (rtt_ms, True)，失败 (None, False)。"""
    if not endpoint or not endpoint.startswith(("http://", "https://")):
        return None, False
    url = endpoint.rstrip("/") + "/api/health"
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=_PROBE_TIMEOUT) as resp:
            resp.read(1)
        return round((time.perf_counter() - t0) * 1000, 1), True
    except Exception:
        return None, False


def _probe_cached(node_id: str, endpoint: str):
    key = (node_id, endpoint)
    now = time.time()
    hit = _PROBE_CACHE.get(key)
    if hit and now - hit[0] < _PROBE_TTL:
        return hit[1], hit[2]
    rtt, ok = _probe(endpoint)
    _PROBE_CACHE[key] = (now, rtt, ok)
    return rtt, ok


def _worlds(conn, tenant: str):
    sql = """
    SELECT w.world_id, w.name, w.visibility, w.tenant_id, w.forked_from,
           w.created_at, w.updated_at,
           (SELECT COUNT(*) FROM world_members m WHERE m.world_id = w.world_id) AS members,
           (SELECT COUNT(*) FROM world_file_refs r
              JOIN files f ON f.id = r.file_id AND f.deleted_at IS NULL
             WHERE r.world_id = w.world_id) AS files,
           (SELECT COALESCE(SUM(COALESCE(v.size, 0)), 0) FROM world_file_refs r
              JOIN files f ON f.id = r.file_id AND f.deleted_at IS NULL
              LEFT JOIN file_versions v ON v.id = f.current_version_id
             WHERE r.world_id = w.world_id) AS bytes
      FROM worlds w
     WHERE COALESCE(w.tenant_id, 'default') = ?
     ORDER BY bytes DESC, w.updated_at DESC
    """
    return [dict(r) for r in conn.execute(sql, (tenant,)).fetchall()]


def _peers(conn):
    rows = [dict(r) for r in conn.execute(
        "SELECT node_id, endpoint, status, last_seen FROM dht_nodes "
        "ORDER BY CASE status WHEN 'online' THEN 0 ELSE 1 END, last_seen DESC LIMIT 24").fetchall()]
    online = [r for r in rows if (r.get("status") or "") == "online"][:8]
    rtts = {}
    if online:
        with ThreadPoolExecutor(max_workers=min(6, len(online))) as ex:
            futs = {ex.submit(_probe_cached, r["node_id"], r["endpoint"] or ""): r["node_id"] for r in online}
            for fut, node_id in futs.items():
                try:
                    rtts[node_id] = fut.result(timeout=_PROBE_TIMEOUT + 0.6)
                except Exception:
                    rtts[node_id] = (None, False)
    out = []
    for r in rows:
        rtt, ok = rtts.get(r["node_id"], (None, None))
        out.append({
            "node_id": r["node_id"],
            "endpoint": r["endpoint"],
            "status": r["status"],
            "last_seen": r["last_seen"],
            "age_s": _age_seconds(r["last_seen"]),
            "rtt_ms": rtt,
            "reachable": ok,
        })
    return out


def _migrations(conn):
    """优先 migration_runs（064 起有真实耗时），否则回落 applied_at。"""
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT version, started_at, duration_ms, ok FROM migration_runs "
            "ORDER BY id DESC LIMIT 20").fetchall()]
        if rows:
            return {"source": "runs", "items": rows}
    except Exception:
        pass
    rows = [dict(r) for r in conn.execute(
        "SELECT version, applied_at AS started_at FROM schema_migrations "
        "ORDER BY applied_at DESC LIMIT 20").fetchall()]
    for r in rows:
        r["duration_ms"] = None
        r["ok"] = 1
    return {"source": "applied_at", "items": rows}


def _disk(conn):
    db_bytes = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
    try:
        blob = conn.execute("SELECT COALESCE(SUM(size), 0) FROM blobs").fetchone()[0]
    except Exception:
        blob = 0
    return {"db_bytes": int(db_bytes), "blob_bytes": int(blob or 0)}


@router.get("/api/hud/overview")
def overview(request: Request):
    tenant = _tenant(request)
    with get_conn() as conn:
        worlds = _worlds(conn, tenant)
        for w in worlds:
            try:
                v = verify_chain(conn, w["world_id"])
                w["ledger"] = {
                    "ok": bool(v["ok"]) and not detect_forks(conn, w["world_id"]),
                    "events": v["count"],
                    "signed": v.get("signed", 0),
                    "unsigned": v.get("unsigned", 0),
                    "error": v["error"],
                    "head": (v["head_hash"] or "")[:12],
                }
            except Exception as exc:
                w["ledger"] = {"ok": False, "events": 0, "signed": 0, "unsigned": 0,
                               "error": f"verify_failed:{exc}", "head": ""}
        peers = _peers(conn)
        migrations = _migrations(conn)
        disk = _disk(conn)
        files = conn.execute("SELECT COUNT(*) FROM files WHERE deleted_at IS NULL").fetchone()[0]
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        members = conn.execute("SELECT COUNT(*) FROM world_members").fetchone()[0]
        tasks = 0
        for table in ("jobs", "outbox"):
            try:
                tasks += conn.execute(f"SELECT COUNT(*) FROM {table} WHERE 1=1").fetchone()[0]
            except Exception:
                pass

    st = migration_status()
    return {
        "node": {
            "node_id": os.getenv("WORKBENCH_NODE_ID", "local"),
            "pid": os.getpid(),
            "started_at": datetime.fromtimestamp(STARTED_AT, timezone.utc).isoformat(timespec="seconds"),
            "uptime_s": int(time.time() - STARTED_AT),
            "db": DB_PATH,
            "tenant": tenant,
            **disk,
        },
        "totals": {"files": files, "chunks": chunks, "worlds": len(worlds), "members": members, "tasks": tasks},
        "schema": {
            "applied": len(st["applied"]),
            "max_version": st["applied"][-1] if st["applied"] else None,
            "pending": st["pending"],
        },
        "worlds": worlds,
        "peers": peers,
        "migrations": migrations,
    }
