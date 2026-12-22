"""宇宙 / 世界：创建、成员、事件链、Fork、发布订阅、公共目录。

阶段 A（v2.0）在原有最小实现上扩展，保持既有行为兼容：
- `POST /api/worlds` 仍接受 `{world_id, name, manifest_json}`，返回 `world_id` / `manifest_hash`；
  已存在的 world_id 走 upsert（不报 409），因为既有测试与前端会重复注册同一世界；
- `GET /api/worlds` 仍返回 `world_id / name / manifest_hash / created_at` 等基础字段；
- 新增成员、Fork（C 语义）、发布与订阅（A 语义）、事件流、公共目录与 star（C 语义）。

身份解析：用 `_uid(request)` 而非强制 `current_user`。053 之前世界接口匿名可用，
直接改成强制登录会打断既有页面与测试；解析不到时记 0（系统/匿名）。
"""
import hashlib
import json
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _uid(request: Request) -> int:
    """尽力解析用户：Bearer → X-User-Id → 0（匿名/系统）。不抛 401。"""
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


def _world_hash(world_id, name, manifest):
    body = json.dumps({"world_id": world_id, "name": name, "manifest": manifest},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def _emit_event(conn, world_id, event_type, payload, actor):
    """写世界事件（P6-5：走可验证账本，body 可复算）。"""
    from app.ledger import append_event
    res = append_event(conn, world_id, event_type, payload, actor)
    return res["hash"]


def _manifest_of(body):
    raw = body.get("manifest")
    if raw is None:
        raw = body.get("manifest_json")
    if raw is None:
        return {}
    if isinstance(raw, str):
        try:
            return json.loads(raw or "{}")
        except Exception:
            return {}
    return raw


@router.post("/api/worlds")
def create_world(body: dict, request: Request):
    user_id = _uid(request)
    tenant_id = body.get("tenant_id") or "default"
    world_id = body.get("world_id") or f"w_{secrets.token_hex(6)}"
    name = body.get("name") or world_id
    manifest = _manifest_of(body)
    visibility = body.get("visibility", "private")
    manifest_hash = _world_hash(world_id, name, manifest)
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO worlds(world_id, tenant_id, name, manifest_hash, manifest_json,
               visibility, created_by) VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(world_id) DO UPDATE SET
                 name=excluded.name,
                 manifest_hash=excluded.manifest_hash,
                 manifest_json=excluded.manifest_json,
                 visibility=excluded.visibility,
                 updated_at=datetime('now')""",
            (world_id, tenant_id, name, manifest_hash,
             json.dumps(manifest, ensure_ascii=False), visibility, user_id or None))
        row = conn.execute("SELECT rowid AS id FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        conn.execute("INSERT OR IGNORE INTO world_members(world_id, user_id, role) VALUES (?,?, 'owner')",
                     (world_id, user_id))
        _emit_event(conn, world_id, "world_created",
                    {"name": name, "manifest_hash": manifest_hash}, user_id)
        conn.commit()
    return {"id": row["id"] if row else None, "world_id": world_id, "name": name,
            "manifest_hash": manifest_hash, "visibility": visibility, "tenant_id": tenant_id}


@router.get("/api/worlds")
def list_worlds(visibility: str = None, limit: int = 50):
    sql = """SELECT w.rowid AS id, w.world_id, w.name, w.manifest_hash, w.visibility, w.tenant_id,
                    w.forked_from, w.parent_world_id, w.created_at, w.manifest_json,
                    COALESCE(s.kind, 'community') AS kind,
                    COALESCE(s.is_default_library, 0) AS is_default_library,
                    (SELECT COUNT(*) FROM world_members m WHERE m.world_id=w.world_id) AS members
             FROM worlds w
             LEFT JOIN world_library_settings s ON s.world_id=w.world_id
             WHERE 1=1"""
    params = []
    if visibility:
        sql += " AND w.visibility=?"
        params.append(visibility)
    sql += " ORDER BY w.created_at DESC, w.world_id DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        try:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            return [_with_planet_spec(r) for r in rows]
        except Exception:  # 059 未应用：退回不带 library 字段的旧查询
            legacy = """SELECT w.rowid AS id, w.world_id, w.name, w.manifest_hash, w.visibility,
                               w.tenant_id, w.forked_from, w.parent_world_id, w.created_at, w.manifest_json,
                               (SELECT COUNT(*) FROM world_members m WHERE m.world_id=w.world_id) AS members
                        FROM worlds w WHERE 1=1"""
            lp = []
            if visibility:
                legacy += " AND w.visibility=?"
                lp.append(visibility)
            legacy += " ORDER BY w.created_at DESC, w.world_id DESC LIMIT ?"
            lp.append(limit)
            return [_with_planet_spec(dict(r)) for r in conn.execute(legacy, lp).fetchall()]


# 星体默认尺寸（km）：治理端没写 manifest.planet 时按可见性给默认值。
DEFAULT_RADIUS_KM = {"private": 2100, "public": 3000}
MIN_RADIUS_KM, MAX_RADIUS_KM = 50, 200000

# R64：半径不只是个数，它决定星图外观（弧长/分段/贴图）与"由远及近"的接近距离。
# 这三档是产品口径，UI 与算力档位都按它选：
#   moon  1737  卫星城 / 小行星，近距离看细节
#   earth 6371  类地行星（默认地球观感，w_lib_t_* 用的就是这档）
#   giant 69911 气态巨行星，远景看轮廓
RADIUS_PRESETS = {"moon": 1737.0, "earth": 6371.0, "giant": 69911.0}


def radius_preset(radius_km: float) -> str:
    """把任意半径归到最近的档位，给前端选外观用（不是四舍五入成档位值）。"""
    try:
        r = float(radius_km)
    except Exception:
        return "earth"
    return min(RADIUS_PRESETS, key=lambda k: abs(RADIUS_PRESETS[k] - r))


def _planet_spec(row: dict) -> dict:
    """从 manifest 里读引擎提供者声明的星体尺寸，缺省按可见性兜底。

    约定：`{"planet": {"radius_km": 6371, "gravity": 9.8, "atmosphere": true}}`
    """
    vis = row.get("visibility") or "private"
    radius = DEFAULT_RADIUS_KM.get(vis, 2100)
    source = "default"
    raw = row.get("manifest_json")
    if raw:
        try:
            manifest = json.loads(raw) if isinstance(raw, str) else (raw or {})
            planet = (manifest or {}).get("planet") or {}
            val = planet.get("radius_km")
            if val is not None:
                radius = max(MIN_RADIUS_KM, min(MAX_RADIUS_KM, float(val)))
                source = "manifest"
        except Exception:
            pass
    return radius, source


def _with_planet_spec(row: dict) -> dict:
    radius, source = _planet_spec(row)
    row.pop("manifest_json", None)
    row["radius_km"] = radius
    row["radius_source"] = source
    row["radius_preset"] = radius_preset(radius)
    return row


@router.post("/api/worlds/{world_id}/planet")
def set_planet(world_id: str, body: dict, request: Request):
    """引擎提供者设置自己世界的星体物理参数（半径/重力/大气）。

    半径写进 manifest.planet.radius_km，前端据此决定星球尺寸与算力档位：
    体积越大，几何分段与贴图分辨率越高，需要的算力越多。
    """
    user_id = _uid(request)
    if not user_id:
        raise HTTPException(401, "login_required")
    body = body or {}
    radius = body.get("radius_km")
    if radius is None:
        raise HTTPException(400, "radius_km_required")
    try:
        radius = float(radius)
    except Exception:
        raise HTTPException(400, "radius_km_invalid")
    if not (MIN_RADIUS_KM <= radius <= MAX_RADIUS_KM):
        raise HTTPException(400, f"radius_out_of_range({MIN_RADIUS_KM}..{MAX_RADIUS_KM})")
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        if not row:
            raise HTTPException(404, "world_not_found")
        owner = conn.execute(
            "SELECT 1 FROM world_members WHERE world_id=? AND user_id=? AND role='owner'",
            (world_id, user_id)).fetchone()
        if not owner and row["created_by"] != user_id:
            raise HTTPException(403, "owner_required")
        try:
            manifest = json.loads(row["manifest_json"] or "{}")
        except Exception:
            manifest = {}
        planet = dict(manifest.get("planet") or {})
        planet["radius_km"] = round(radius, 3)
        for key in ("gravity_ms2", "atmosphere", "ring", "name"):
            if key in body:
                planet[key] = body[key]
        # R42：世界锚点（这栋城市钉在地球哪一点）。进楼要靠它换算经纬，否则只能吃默认惠州。
        if "lat" in body or "lon" in body:
            try:
                lat = float(body.get("lat")) if body.get("lat") is not None else None
                lon = float(body.get("lon")) if body.get("lon") is not None else None
            except (TypeError, ValueError):
                raise HTTPException(400, "bad_latlon")
            if lat is None or lon is None:
                raise HTTPException(400, "lat_lon_both_required")
            if abs(lat) > 89.9 or abs(lon) > 180:
                raise HTTPException(400, "bad_latlon")
            planet["lat"] = round(lat, 7)
            planet["lon"] = round(lon, 7)
            if body.get("anchor_name"):
                planet["anchor_name"] = str(body["anchor_name"])[:24]
        manifest["planet"] = planet
        manifest_hash = _world_hash(world_id, row["name"], manifest)
        conn.execute("UPDATE worlds SET manifest_json=?, manifest_hash=?, updated_at=datetime('now') "
                     "WHERE world_id=?", (json.dumps(manifest, ensure_ascii=False), manifest_hash, world_id))
        _emit_event(conn, world_id, "planet_configured",
                    {"radius_km": planet["radius_km"], "manifest_hash": manifest_hash}, user_id)
        conn.commit()
    return {"world_id": world_id, "planet": planet, "radius_km": planet["radius_km"],
            "radius_preset": radius_preset(planet["radius_km"]),
            "manifest_hash": manifest_hash}


@router.get("/api/worlds/catalog")
def catalog(limit: int = 50, sort: str = "popular"):
    """公共宇宙目录（C 语义）。057 未应用时退回 worlds 表。"""
    order = {
        "popular": "star_count DESC, forked_count DESC",
        "new": "published_at DESC",
        "forked": "forked_count DESC",
    }.get(sort, "star_count DESC")
    with get_conn() as conn:
        try:
            return [dict(r) for r in conn.execute(
                f"SELECT * FROM world_catalog WHERE visibility='public' ORDER BY {order} LIMIT ?",
                (limit,)).fetchall()]
        except Exception:
            return [dict(r) for r in conn.execute(
                "SELECT world_id, name, visibility, created_at FROM worlds "
                "WHERE visibility='public' ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()]


@router.get("/api/worlds/{world_id}")
def get_world(world_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        if not row:
            return {"error": "not_found"}
        members = [dict(r) for r in conn.execute(
            "SELECT m.user_id, m.role, m.joined_at, u.username "
            "FROM world_members m LEFT JOIN users u ON u.id=m.user_id "
            "WHERE m.world_id=?", (world_id,)).fetchall()]
        events = [dict(r) for r in conn.execute(
            "SELECT id, event_type, payload_json, actor, hash, created_at "
            "FROM world_events WHERE world_id=? ORDER BY id DESC LIMIT 50",
            (world_id,)).fetchall()]
        try:
            settings = conn.execute("SELECT * FROM world_library_settings WHERE world_id=?",
                                    (world_id,)).fetchone()
        except Exception:  # 059 未应用
            settings = None
    return {**dict(row), "settings": dict(settings) if settings else {},
            "members": members, "events": events}


@router.post("/api/worlds/{world_id}/join")
def join_world(world_id: str, request: Request):
    user_id = _uid(request)
    with get_conn() as conn:
        w = conn.execute("SELECT world_id, visibility FROM worlds WHERE world_id=?",
                         (world_id,)).fetchone()
        if not w:
            raise HTTPException(404, "world_not_found")
        if w["visibility"] == "private":
            owner = conn.execute(
                "SELECT user_id FROM world_members WHERE world_id=? AND role='owner'",
                (world_id,)).fetchone()
            if owner and owner["user_id"] and user_id and owner["user_id"] != user_id:
                raise HTTPException(403, "private_world_invite_required")
        existing = conn.execute("SELECT id FROM world_members WHERE world_id=? AND user_id=?",
                                (world_id, user_id)).fetchone()
        if existing:
            return {"world_id": world_id, "user_id": user_id, "idempotent": True}
        conn.execute("INSERT INTO world_members(world_id, user_id, role) VALUES (?,?, 'member')",
                     (world_id, user_id))
        _emit_event(conn, world_id, "member_joined", {"user_id": user_id}, user_id)
        conn.commit()
    return {"world_id": world_id, "user_id": user_id, "status": "joined"}


@router.post("/api/worlds/{world_id}/leave")
def leave_world(world_id: str, request: Request):
    user_id = _uid(request)
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM world_members WHERE world_id=? AND user_id=? AND role!='owner'",
            (world_id, user_id))
        if cur.rowcount:
            _emit_event(conn, world_id, "member_left", {"user_id": user_id}, user_id)
        conn.commit()
    return {"world_id": world_id, "user_id": user_id, "left": cur.rowcount > 0}


@router.post("/api/worlds/{world_id}/fork")
def fork_world(world_id: str, body: dict | None, request: Request):
    """Fork 语义（C）：复制父世界 manifest，记 forked_from + fork_records。"""
    body = body or {}
    user_id = _uid(request)
    new_world_id = body.get("world_id") or f"w_{secrets.token_hex(6)}"
    tenant_id = body.get("tenant_id") or "default"
    with get_conn() as conn:
        parent = conn.execute("SELECT * FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        if not parent:
            raise HTTPException(404, "parent_world_not_found")
        if conn.execute("SELECT world_id FROM worlds WHERE world_id=?", (new_world_id,)).fetchone():
            raise HTTPException(409, "world_exists")
        manifest = _manifest_of(body)
        if not manifest and parent["manifest_json"]:
            try:
                manifest = json.loads(parent["manifest_json"] or "{}")
            except Exception:
                manifest = {}
        name = body.get("name") or f"{parent['name'] or world_id} (fork)"
        manifest_hash = _world_hash(new_world_id, name, manifest)
        conn.execute(
            """INSERT INTO worlds(world_id, tenant_id, name, manifest_hash, manifest_json,
               visibility, forked_from, parent_world_id, created_by)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (new_world_id, tenant_id, name, manifest_hash,
             json.dumps(manifest, ensure_ascii=False), body.get("visibility", "private"),
             world_id, world_id, user_id or None))
        conn.execute("INSERT OR IGNORE INTO world_members(world_id, user_id, role) VALUES (?,?, 'owner')",
                     (new_world_id, user_id))
        conn.execute("INSERT INTO fork_records(parent_world_id, child_world_id, forked_by) VALUES (?,?,?)",
                     (world_id, new_world_id, user_id))
        # v4.0：Fork 复制「文件引用清单」，不复制 blob；私有父世界只对成员复制
        try:
            from app.world_library import recompute_manifest
            readable = parent["visibility"] == "public" or conn.execute(
                "SELECT id FROM world_members WHERE world_id=? AND user_id=?",
                (world_id, user_id)).fetchone()
            if readable:
                conn.execute(
                    """INSERT OR IGNORE INTO world_file_refs(world_id, file_id, added_by, note)
                       SELECT ?, file_id, ?, note FROM world_file_refs WHERE world_id=?""",
                    (new_world_id, user_id, world_id))
            conn.execute(
                """INSERT OR IGNORE INTO world_library_settings
                   (world_id, tenant_id, kind, is_default_library, auto_include_new_files, root_path)
                   VALUES (?,?, 'fork', 0, 0, '/')""",
                (new_world_id, tenant_id))
            recompute_manifest(conn, new_world_id)
        except Exception:
            pass  # 059 未应用
        try:
            conn.execute("UPDATE world_catalog SET forked_count=forked_count+1, updated_at=datetime('now') "
                         "WHERE world_id=?", (world_id,))
        except Exception:
            pass  # 057 未应用
        _emit_event(conn, world_id, "forked_to", {"child_world_id": new_world_id}, user_id)
        _emit_event(conn, new_world_id, "forked_from", {"parent_world_id": world_id}, user_id)
        conn.commit()
    return {"world_id": new_world_id, "forked_from": world_id, "manifest_hash": manifest_hash}


@router.post("/api/worlds/{world_id}/publish")
def publish_world(world_id: str, body: dict | None, request: Request):
    """联邦语义（A）：把世界发布到公共目录。"""
    user_id = _uid(request)
    visibility = (body or {}).get("visibility", "public")
    with get_conn() as conn:
        row = conn.execute("SELECT name, created_by FROM worlds WHERE world_id=?",
                           (world_id,)).fetchone()
        if not row:
            raise HTTPException(404, "world_not_found")
        owner = conn.execute(
            "SELECT user_id FROM world_members WHERE world_id=? AND role='owner'",
            (world_id,)).fetchone()
        if owner and owner["user_id"] and user_id and owner["user_id"] != user_id:
            raise HTTPException(403, "owner_required")
        conn.execute("UPDATE worlds SET visibility=?, updated_at=datetime('now') WHERE world_id=?",
                     (visibility, world_id))
        try:
            conn.execute(
                """INSERT INTO world_catalog(world_id, name, visibility, publisher_id)
                   VALUES (?,?,?,?) ON CONFLICT(world_id) DO UPDATE SET
                     visibility=excluded.visibility, updated_at=datetime('now')""",
                (world_id, row["name"], visibility, user_id or row["created_by"]))
        except Exception:
            pass  # 057 未应用：目录表不存在时只改 worlds.visibility
        _emit_event(conn, world_id, "published", {"visibility": visibility}, user_id)
        conn.commit()
    return {"world_id": world_id, "visibility": visibility}


@router.post("/api/worlds/{world_id}/star")
def star_world(world_id: str, request: Request):
    user_id = _uid(request)
    with get_conn() as conn:
        try:
            cur = conn.execute("INSERT OR IGNORE INTO world_stars(world_id, user_id) VALUES (?,?)",
                               (world_id, user_id))
            if cur.rowcount:
                conn.execute("UPDATE world_catalog SET star_count=star_count+1 WHERE world_id=?",
                             (world_id,))
            conn.commit()
        except Exception:
            return {"world_id": world_id, "starred": False, "reason": "catalog_unavailable"}
    return {"world_id": world_id, "starred": cur.rowcount > 0}


@router.get("/api/worlds/{world_id}/events")
def list_events(world_id: str, since_id: int = 0, limit: int = 100):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM world_events WHERE world_id=? AND id>? ORDER BY id ASC LIMIT ?",
            (world_id, since_id, limit)).fetchall()]


@router.get("/api/worlds/{world_id}/subscriptions")
def list_subscriptions(world_id: str):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM world_subscriptions WHERE world_id=? ORDER BY id DESC",
            (world_id,)).fetchall()]


@router.post("/api/worlds/{world_id}/subscribe")
def subscribe_world(world_id: str, body: dict, request: Request):
    user_id = _uid(request)
    node_id = body.get("node_id")
    if not node_id:
        raise HTTPException(400, "node_id_required")
    with get_conn() as conn:
        if not conn.execute("SELECT world_id FROM worlds WHERE world_id=?", (world_id,)).fetchone():
            raise HTTPException(404, "world_not_found")
        existing = conn.execute(
            "SELECT id FROM world_subscriptions WHERE world_id=? AND node_id=?",
            (world_id, node_id)).fetchone()
        if existing:
            return {"world_id": world_id, "node_id": node_id, "idempotent": True}
        conn.execute(
            "INSERT INTO world_subscriptions(world_id, node_id, endpoint, subscribed_by) VALUES (?,?,?,?)",
            (world_id, node_id, body.get("endpoint", ""), user_id))
        conn.commit()
    return {"world_id": world_id, "node_id": node_id, "subscribed": True}


@router.delete("/api/worlds/{world_id}/subscribe/{node_id}")
def unsubscribe_world(world_id: str, node_id: str):
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM world_subscriptions WHERE world_id=? AND node_id=?",
                           (world_id, node_id))
        conn.commit()
    return {"world_id": world_id, "node_id": node_id, "removed": cur.rowcount > 0}


@router.get("/api/universe/worlds")
def universe():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM universe_worlds ORDER BY last_seen DESC").fetchall()]


