"""世界数据集（world delta）落库 + 服务端签名。

R125 要解决的问题：精灵改出来的世界（太阳/雾/树/行人/载具/物品/建筑/来路）此前只写在
浏览器 `localStorage`，一换机器就没了，也没有任何"这份数据没被改过"的凭据。

设计取舍（写清楚，免得下一轮又有人想歪）：
- **只存"增量"**：payload 就是前端 `SP.delta` 那一份（含 log/worldId/version），
  不下发、不重算场景几何；服务端不做业务解释，只负责"存 + 算摘要 + 签名"。
- **摘要用规范 JSON**：`sort_keys=True, separators=(',',':')` 后 sha256。
  浏览器端要能复算同一个摘要，所以必须约定死序列化方式，不能用 Python 默认的带空格输出。
- **签名用 HMAC**：`HMAC(secret, world_id|uid|SHA256)`，取前 32 位 hex。
  不是非对称签名：这轮要的是"服务端认可过这份数据"，不是对外可验证的公开凭证；
  真要做跨节点可验证，再换 ed25519（`compute_verify.py` 里已经有现成实现）。
- **按 (world_id, uid) 一份**：同一个人在不同世界各存一份；别人的世界读不到你的增量。
- **version 单调递增**：客户端带上自己以为的版本号，服务端只在"服务器版本 ≤ 客户端版本"
  时接受写入（避免旧机器把新数据覆盖回去）。

接口：
- `POST /api/worlds/{world_id}/delta`  {payload, version?} → {version, hash, sig, updated_at}
- `GET  /api/worlds/{world_id}/delta`  → {version, hash, sig, payload, updated_at, sig_ok}
- `GET  /api/worlds/{world_id}/delta/history?limit=` 最近的几版摘要（只有 hash/sig/时间，不回放明文）
"""
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from app.auth import resolve_user
from app.db import get_conn

router = APIRouter()

MAX_PAYLOAD = 1_000_000   # 1 MB：增量就是几十个对象，超过这个量级说明有人往里塞了别的东西


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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


def _secret() -> bytes:
    s = os.environ.get("WB_WORLD_SECRET") or os.environ.get("WB_COGNITION_SECRET") or ""
    if s:
        return s.encode()
    # 没配密钥时用进程内固定值：只保证"服务端认过"，不保证跨部署一致。
    # 这与 cognition.py 的取舍一致（那套也是先能跑、再谈密钥管理）。
    return b"wb-world-delta-v1"


def canonical(payload) -> str:
    """浏览器端必须用同一套序列化复算摘要（JSON.stringify 的键序不稳，不能直接用）。"""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(payload) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def sign(world_id: str, uid: int, hash_hex: str) -> str:
    msg = f"{world_id}|{uid}|{hash_hex}".encode("utf-8")
    return hmac.new(_secret(), msg, hashlib.sha256).hexdigest()[:32]


def _ensure(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS world_delta (
               world_id   TEXT    NOT NULL,
               user_id    INTEGER NOT NULL,
               payload    TEXT    NOT NULL,
               hash       TEXT    NOT NULL,
               sig        TEXT    NOT NULL,
               version    INTEGER NOT NULL DEFAULT 1,
               updated_at TEXT    NOT NULL,
               PRIMARY KEY (world_id, user_id))"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS world_delta_history (
               id         INTEGER PRIMARY KEY AUTOINCREMENT,
               world_id   TEXT    NOT NULL,
               user_id    INTEGER NOT NULL,
               hash       TEXT    NOT NULL,
               sig        TEXT    NOT NULL,
               version    INTEGER NOT NULL,
               size       INTEGER NOT NULL,
               created_at TEXT    NOT NULL)"""
    )
    conn.commit()


@router.post("/api/worlds/{world_id}/delta")
def put_world_delta(world_id: str, body: dict, request: Request):
    payload = body.get("payload")
    if not isinstance(payload, (dict, list)):
        raise HTTPException(status_code=400, detail="payload 必须是对象")
    text = canonical(payload)
    if len(text.encode("utf-8")) > MAX_PAYLOAD:
        raise HTTPException(status_code=413, detail=f"增量超过 {MAX_PAYLOAD // 1000} KB")
    uid = _uid(request)
    want = body.get("version")
    h = digest(payload)
    s = sign(world_id, uid, h)
    conn = get_conn()
    _ensure(conn)
    row = conn.execute(
        "SELECT version FROM world_delta WHERE world_id=? AND user_id=?", (world_id, uid)
    ).fetchone()
    cur = int(row["version"]) if row else 0
    # 旧机器不能把新数据覆盖回去：客户端版本低于服务端就直接回当前版本，不写。
    if want is not None:
        try:
            if int(want) < cur:
                raise HTTPException(status_code=409, detail={"conflict": "stale_version", "server_version": cur})
        except (TypeError, ValueError):
            pass
    nv = cur + 1
    at = _now()
    conn.execute(
        """INSERT INTO world_delta(world_id, user_id, payload, hash, sig, version, updated_at)
           VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(world_id, user_id) DO UPDATE SET
             payload=excluded.payload, hash=excluded.hash, sig=excluded.sig,
             version=excluded.version, updated_at=excluded.updated_at""",
        (world_id, uid, text, h, s, nv, at),
    )
    conn.execute(
        """INSERT INTO world_delta_history(world_id, user_id, hash, sig, version, size, created_at)
           VALUES(?,?,?,?,?,?,?)""",
        (world_id, uid, h, s, nv, len(text.encode("utf-8")), at),
    )
    conn.commit()
    return {"ok": True, "world_id": world_id, "version": nv, "hash": h, "sig": s,
            "updated_at": at, "bytes": len(text.encode("utf-8"))}


@router.get("/api/worlds/{world_id}/delta")
def get_world_delta(world_id: str, request: Request):
    uid = _uid(request)
    conn = get_conn()
    _ensure(conn)
    row = conn.execute(
        "SELECT payload, hash, sig, version, updated_at FROM world_delta WHERE world_id=? AND user_id=?",
        (world_id, uid),
    ).fetchone()
    if not row:
        return {"ok": False, "world_id": world_id, "version": 0, "payload": None}
    payload = json.loads(row["payload"])
    h = digest(payload)
    return {
        "ok": True, "world_id": world_id, "version": int(row["version"]),
        "hash": row["hash"], "sig": row["sig"], "updated_at": row["updated_at"],
        "payload": payload,
        # sig_ok 是"库里的摘要与签名仍然自洽"——能发现表被手改过，但不能证明这份数据是本人写的
        "sig_ok": (h == row["hash"]) and hmac.compare_digest(sign(world_id, uid, h), row["sig"]),
    }


@router.get("/api/worlds/{world_id}/delta/history")
def world_delta_history(world_id: str, request: Request, limit: int = 20):
    uid = _uid(request)
    conn = get_conn()
    _ensure(conn)
    rows = conn.execute(
        """SELECT hash, sig, version, size, created_at FROM world_delta_history
           WHERE world_id=? AND user_id=? ORDER BY id DESC LIMIT ?""",
        (world_id, uid, max(1, min(100, int(limit)))),
    ).fetchall()
    return {"world_id": world_id, "items": [dict(r) for r in rows]}
