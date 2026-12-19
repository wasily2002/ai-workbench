"""世界图书馆引擎：默认世界 = 自己的星球 = 图书馆；世界与工作台文件联动。

设计约束（v4.0）：
- 不复制文件二进制，世界只存 `world_file_refs` 引用；
- 每个租户最多一个 `is_default_library=1` 的世界（唯一部分索引保证）；
- 新文件导入后按 `auto_include_new_files` 自动进默认图书馆；
- 世界 manifest 只由「引用到的 file_id + version_id + blob sha256」重算，便于 Fork/校验。

所有函数接收外部 conn，由调用方决定事务边界（与 app/worlds_api.py 一致）。
"""
import hashlib
import json
from datetime import datetime, timezone

from app.db import get_conn


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _emit(conn, world_id, event_type, payload, actor):
    from app.worlds_api import _emit_event
    return _emit_event(conn, world_id, event_type, payload, actor)


def tables_ready(conn) -> bool:
    """059 未应用时所有入口安全降级。"""
    try:
        conn.execute("SELECT 1 FROM world_library_settings LIMIT 1")
        conn.execute("SELECT 1 FROM world_file_refs LIMIT 1")
        return True
    except Exception:
        return False


def default_library_world(conn, tenant_id: str):
    row = conn.execute(
        """SELECT w.* FROM worlds w
           JOIN world_library_settings s ON s.world_id = w.world_id
           WHERE s.tenant_id=? AND s.is_default_library=1 LIMIT 1""",
        (tenant_id,)).fetchone()
    return row


def default_library_world_id(conn, tenant_id: str):
    row = default_library_world(conn, tenant_id)
    return row["world_id"] if row else None


def ensure_default_library(conn, tenant_id: str, user_id: int = None):
    """创建/修复租户默认图书馆世界，并回填该租户已有文件引用。"""
    if not tables_ready(conn):
        return None
    row = default_library_world(conn, tenant_id)
    if row:
        world_id = row["world_id"]
        world = conn.execute("SELECT world_id FROM worlds WHERE world_id=?", (world_id,)).fetchone()
        if not world:
            conn.execute(
                """INSERT OR IGNORE INTO worlds
                   (world_id, tenant_id, name, manifest_hash, manifest_json, visibility, created_by)
                   VALUES (?,?,?,?,?,?,?)""",
                (world_id, tenant_id, "我的图书馆", "", "{}", "private", user_id))
    else:
        world_id = f"w_lib_{tenant_id}"
        conn.execute(
            """INSERT OR IGNORE INTO worlds
               (world_id, tenant_id, name, manifest_hash, manifest_json, visibility, created_by)
               VALUES (?,?,?,?,?,?,?)""",
            (world_id, tenant_id, "我的图书馆", "", "{}", "private", user_id))
        conn.execute(
            """INSERT OR IGNORE INTO world_library_settings
               (world_id, tenant_id, kind, is_default_library, auto_include_new_files, root_path)
               VALUES (?,?, 'library', 1, 1, '/')""",
            (world_id, tenant_id))
    if user_id:
        conn.execute(
            "INSERT OR IGNORE INTO world_members(world_id, user_id, role) VALUES (?,?, 'owner')",
            (world_id, user_id))
    # 回填该租户已有文件（幂等）
    conn.execute(
        """INSERT OR IGNORE INTO world_file_refs(world_id, file_id, added_by)
           SELECT ?, id, ? FROM files
           WHERE tenant_id=? AND deleted_at IS NULL""",
        (world_id, user_id, tenant_id))
    recompute_manifest(conn, world_id)
    return world_id


def recompute_manifest(conn, world_id: str) -> str:
    rows = conn.execute(
        """SELECT f.id, f.current_version_id, fv.blob_sha256
           FROM world_file_refs r
           JOIN files f ON f.id = r.file_id
           LEFT JOIN file_versions fv ON fv.id = f.current_version_id
           WHERE r.world_id=? AND f.deleted_at IS NULL
           ORDER BY f.id""",
        (world_id,)).fetchall()
    body = [{"file_id": r["id"], "version_id": r["current_version_id"],
             "sha256": r["blob_sha256"] or ""} for r in rows]
    h = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    conn.execute(
        """UPDATE world_library_settings SET manifest_hash=?, updated_at=datetime('now')
           WHERE world_id=?""", (h, world_id))
    conn.execute("UPDATE worlds SET manifest_hash=?, updated_at=datetime('now') WHERE world_id=?",
                 (h, world_id))
    return h


def add_file(conn, world_id: str, file_id: int, user_id: int = None, note: str = ""):
    cur = conn.execute(
        """INSERT OR IGNORE INTO world_file_refs(world_id, file_id, added_by, note)
           VALUES (?,?,?,?)""",
        (world_id, file_id, user_id, note))
    recompute_manifest(conn, world_id)
    if cur.rowcount:
        _emit(conn, world_id, "file_added", {"file_id": file_id, "note": note}, user_id)
    return {"world_id": world_id, "file_id": file_id, "added": bool(cur.rowcount)}


def remove_file(conn, world_id: str, file_id: int, user_id: int = None):
    cur = conn.execute(
        "DELETE FROM world_file_refs WHERE world_id=? AND file_id=?",
        (world_id, file_id))
    recompute_manifest(conn, world_id)
    if cur.rowcount:
        _emit(conn, world_id, "file_removed", {"file_id": file_id}, user_id)
    return {"world_id": world_id, "file_id": file_id, "removed": cur.rowcount > 0}


def auto_include_file(conn, tenant_id: str, file_id: int, user_id: int = None):
    """导入后自动进默认图书馆；没有默认图书馆时静默跳过（不阻断导入）。"""
    if not tables_ready(conn):
        return None
    row = conn.execute(
        "SELECT world_id, auto_include_new_files FROM world_library_settings "
        "WHERE tenant_id=? AND is_default_library=1 LIMIT 1", (tenant_id,)).fetchone()
    if not row or not row["auto_include_new_files"]:
        return None
    world_id = row["world_id"]
    cur = conn.execute(
        "INSERT OR IGNORE INTO world_file_refs(world_id, file_id, added_by) VALUES (?,?,?)",
        (world_id, file_id, user_id))
    recompute_manifest(conn, world_id)
    if cur.rowcount:
        _emit(conn, world_id, "file_added", {"file_id": file_id, "auto": True}, user_id)
    return world_id


def overview(conn, world_id: str, user_id: int = None):
    world = conn.execute("SELECT * FROM worlds WHERE world_id=?", (world_id,)).fetchone()
    settings = conn.execute(
        "SELECT * FROM world_library_settings WHERE world_id=?", (world_id,)).fetchone()
    files_count = conn.execute(
        """SELECT COUNT(*) c FROM world_file_refs r JOIN files f ON f.id=r.file_id
           WHERE r.world_id=? AND f.deleted_at IS NULL""", (world_id,)).fetchone()["c"]
    chunks_count = conn.execute(
        """SELECT COUNT(*) c FROM chunks c JOIN world_file_refs r ON r.file_id=c.file_id
           WHERE r.world_id=?""", (world_id,)).fetchone()["c"]
    recent = [dict(r) for r in conn.execute(
        """SELECT f.id, f.title, f.mime, f.source_type, f.created_at, r.pinned, r.note
           FROM world_file_refs r JOIN files f ON f.id=r.file_id
           WHERE r.world_id=? AND f.deleted_at IS NULL
           ORDER BY r.pinned DESC, f.id DESC LIMIT 20""", (world_id,)).fetchall()]
    tags = [dict(r) for r in conn.execute(
        """SELECT t.id, t.name, COUNT(DISTINCT ft.file_id) c
           FROM tags t
           JOIN file_tags ft ON ft.tag_id=t.id
           JOIN world_file_refs r ON r.file_id=ft.file_id AND r.world_id=?
           GROUP BY t.id ORDER BY c DESC""", (world_id,)).fetchall()]
    collections = [dict(r) for r in conn.execute(
        "SELECT * FROM collections WHERE tenant_id=? ORDER BY id DESC LIMIT 50",
        (world["tenant_id"] if world else "default",)).fetchall()]
    return {
        "world": dict(world) if world else {},
        "settings": dict(settings) if settings else {},
        "stats": {"files": files_count, "chunks": chunks_count},
        "recent_files": recent,
        "tags": tags,
        "collections": collections,
    }


def list_files(conn, world_id: str, q: str = "", limit: int = 100, offset: int = 0):
    sql = """SELECT f.id, f.title, f.mime, f.source_type, f.created_at,
                    r.added_at, r.pinned, r.note
             FROM world_file_refs r JOIN files f ON f.id=r.file_id
             WHERE r.world_id=? AND f.deleted_at IS NULL"""
    params = [world_id]
    if q:
        sql += " AND (f.title LIKE ? OR f.original_path LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    sql += " ORDER BY r.pinned DESC, f.id DESC LIMIT ? OFFSET ?"
    params += [int(limit), int(offset)]
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def search_in_world(conn, world_id: str, query: str, limit: int = 20):
    from app.indexer import build_match_query
    match = build_match_query(query)
    if not match:
        return []
    rows = conn.execute(
        """SELECT c.id, c.file_id, c.version_id, c.chunk_text, c.heading_path,
                  c.start_offset, c.end_offset, f.title
           FROM chunks c
           JOIN chunks_fts fts ON fts.chunk_id = c.id
           JOIN files f ON f.id = c.file_id
           JOIN world_file_refs r ON r.file_id = c.file_id AND r.world_id = ?
           WHERE chunks_fts MATCH ? AND f.deleted_at IS NULL LIMIT ?""",
        (world_id, match, int(limit))).fetchall()
    return [dict(r) for r in rows]


def ask_in_world(world_id: str, query: str):
    from app.ask import SYSTEM_PROMPT, build_context, call_ollama
    from app.config import settings
    with get_conn() as conn:
        chunks = search_in_world(conn, world_id, query, 5)
    now = _now()
    if not chunks:
        return {"answer": "这个星球/图书馆里没有找到相关内容。", "sources": [],
                "ai_generated": True, "model": settings.LLM_MODEL,
                "generated_at": now, "ai_label": "AI 生成，请核对来源",
                "world_id": world_id}
    context = build_context(chunks)
    prompt = f"{SYSTEM_PROMPT}\n\n资料：\n{context}\n\n问题：{query}\n"
    try:
        answer = call_ollama(prompt, settings.LLM_MODEL)
    except Exception:
        answer = "Ollama 不可用，以下是检索片段：\n" + context
    sources = [{"index": i + 1, "file_id": c["file_id"], "version_id": c.get("version_id"),
                "chunk_id": c["id"], "title": c.get("title") or "unnamed", "matched_by": "fts"}
               for i, c in enumerate(chunks)]
    return {"answer": answer, "sources": sources, "ai_generated": True,
            "model": settings.LLM_MODEL, "generated_at": now,
            "ai_label": "AI 生成，请核对来源", "world_id": world_id}
