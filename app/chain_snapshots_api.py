"""链上快照（chain snapshots）：把引擎对外发布的星体图，落成一条可校验、离线可读的记录。

问题：星际视图里，远处看到的是「引擎发布给外部的图片」，靠近才接入引擎数据库。
如果这张图只由客户端临时烘焙，就既不可校验也不可复用，离线场景也没有依据。

做法：
- 服务端按 `world_id` 派生一份**确定性描述符**（行星类型 kind、噪声种子 seed、尺寸、投影方式、版本），
  客户端拿到描述符就能重放出同一张图；
- 把描述符的 SHA-256 落库（`chain_snapshots.sha256`），既用于校验，也用于缓存键；
- 发布动作写一条世界账本事件（`chain_snapshot_published`），与既有可验证账本串起来；
- 读取接口匿名可用——链上数据本就该在引擎不参与时也能取到。

确定性约定（必须与前端 `hud/universe3d.html` 完全一致，改动需同时改两边）：
- hash  = FNV-1a 32 位，输入 `"chain:" + world_id` 的 UTF-8 字节
- block = 1000000 + hash % 8999991
- snapshot_at = 2026-12-20T00:00:00Z - (hash % 259200) 秒
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Request

from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()

BASE_TS = datetime(2026, 12, 20, tzinfo=timezone.utc)
DESCRIPTOR_VERSION = 1
PROJECTION = "ortho-equirect"
SIZE = 256


def _fnv1a(text: str) -> int:
    h = 2166136261
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def _planet_kind(world_id: str, hash32: int, is_public: bool, is_default: bool) -> str:
    """与前端 planetKind 的选取规则保持一致（默认世界地球、公开世界地球/海洋/冰、私有世界四选一）。"""
    if is_default:
        return "earth"
    if is_public:
        return ["ocean", "earth", "ice"][hash32 % 3]
    return ["desert", "ice", "gas", "volcanic"][hash32 % 4]


def derive_descriptor(world_id: str, is_public: bool = False, is_default: bool = False) -> dict:
    h = _fnv1a("chain:" + world_id)
    kind = _planet_kind(world_id, _fnv1a(world_id), is_public, is_default)
    spec = {
        "version": DESCRIPTOR_VERSION,
        "world_id": world_id,
        "kind": kind,
        "seed": world_id,
        "size": SIZE,
        "projection": PROJECTION,
    }
    block = 1000000 + h % 8999991
    snapshot_at = (BASE_TS - timedelta(seconds=h % 259200)).strftime("%Y-%m-%d %H:%M:%S")
    digest = hashlib.sha256(
        json.dumps(spec, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {
        "world_id": world_id,
        "block": block,
        "sha256": digest,
        "snapshot_at": snapshot_at,
        "spec": spec,
    }


def _uid(request: Request) -> int:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        uid = resolve_user(auth.split(" ", 1)[1].strip())
        if uid:
            return uid
    return 0


def _world_flags(conn, world_id: str):
    """是否公开 / 是否某个租户的默认图书馆（默认图书馆即前端认的「我的星球」）。"""
    try:
        row = conn.execute(
            "SELECT visibility FROM worlds WHERE world_id = ?", (world_id,)
        ).fetchone()
    except Exception:
        row = None
    if row is None:
        return False, False
    is_public = row["visibility"] == "public"
    try:
        hit = conn.execute(
            "SELECT 1 FROM world_library_settings WHERE world_id=? AND is_default_library=1 LIMIT 1",
            (world_id,),
        ).fetchone()
        is_default = bool(hit)
    except Exception:
        is_default = False
    return is_public, is_default


def _row_to_json(row) -> dict:
    try:
        spec = json.loads(row["spec_json"] or "{}")
    except Exception:
        spec = {}
    return {
        "world_id": row["world_id"],
        "block": row["block"],
        "sha256": row["sha256"],
        "snapshot_at": row["snapshot_at"],
        "spec": spec,
        "published_by": row["published_by"],
        "created_at": row["created_at"],
    }


@router.get("/api/chain_snapshots")
def list_chain_snapshots(limit: int = 200):
    """列出已发布的链上快照（匿名可读，按块高倒序）。"""
    limit = max(1, min(int(limit or 200), 1000))
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM chain_snapshots ORDER BY block DESC LIMIT ?", (limit,)
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) AS c FROM chain_snapshots").fetchone()["c"]
    finally:
        conn.close()
    return {"total": total, "items": [_row_to_json(r) for r in rows]}


@router.get("/api/worlds/{world_id}/chain_snapshot")
def get_chain_snapshot(world_id: str):
    """取单个世界的链上快照；未发布时 404，并给出可用的派生描述符供客户端兜底。"""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM chain_snapshots WHERE world_id = ?", (world_id,)
        ).fetchone()
        if not row:
            raise HTTPException(
                status_code=404,
                detail={"message": "该世界还没有发布链上快照", "derived": derive_descriptor(world_id)},
            )
        return _row_to_json(row)
    finally:
        conn.close()


@router.post("/api/worlds/{world_id}/chain_snapshot")
def publish_chain_snapshot(world_id: str, request: Request):
    """发布（或刷新）链上快照：登录用户可写，写后追加一条世界账本事件。"""
    uid = _uid(request)
    if not uid:
        raise HTTPException(status_code=401, detail="需要登录后发布链上快照")

    conn = get_conn()
    try:
        is_public, is_default = _world_flags(conn, world_id)
        desc = derive_descriptor(world_id, is_public=is_public, is_default=is_default)
        spec_json = json.dumps(desc["spec"], sort_keys=True, ensure_ascii=False)
        conn.execute(
            """INSERT INTO chain_snapshots(world_id, block, sha256, snapshot_at, spec_json, published_by)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(world_id) DO UPDATE SET
                 block=excluded.block, sha256=excluded.sha256,
                 snapshot_at=excluded.snapshot_at, spec_json=excluded.spec_json,
                 published_by=excluded.published_by, created_at=datetime('now')""",
            (world_id, desc["block"], desc["sha256"], desc["snapshot_at"], spec_json, uid),
        )
        conn.commit()
        try:
            from app.ledger import append_event

            append_event(
                conn, world_id, "chain_snapshot_published",
                {"block": desc["block"], "sha256": desc["sha256"], "spec": desc["spec"]},
                f"user:{uid}",
            )
            conn.commit()
        except Exception:
            # 账本事件失败不回滚快照本体（世界可能尚未建链）
            pass
        row = conn.execute(
            "SELECT * FROM chain_snapshots WHERE world_id = ?", (world_id,)
        ).fetchone()
        return _row_to_json(row)
    finally:
        conn.close()
