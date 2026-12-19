from fastapi import APIRouter, HTTPException, Query
from app.db import get_conn
router = APIRouter()

@router.get("/api/files/list")
def list_files(source_type: str = None, limit: int = 100):
    with get_conn() as conn:
        sql = "SELECT id, title, mime, source_type, created_at FROM files WHERE deleted_at IS NULL"
        params = []
        if source_type: sql += " AND source_type=?"; params.append(source_type)
        sql += " ORDER BY id DESC LIMIT ?"; params.append(limit)
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

@router.get("/api/files/{file_id}/versions")
def file_versions(file_id: int):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM file_versions WHERE file_id=? ORDER BY id DESC", (file_id,)).fetchall()]

@router.get("/api/files/{file_id}/versions/{version_id}/chunk")
def get_chunk(file_id: int, version_id: int, chunk: int = Query(..., alias="chunk")):
    with get_conn() as conn:
        r = conn.execute("SELECT chunk_text, start_offset, end_offset FROM chunks WHERE file_id=? AND version_id=? AND chunk_index=?",
                         (file_id, version_id, chunk)).fetchone()
    if not r: raise HTTPException(404, "chunk_not_found")
    return dict(r)

@router.delete("/api/files/{file_id}")
def delete_file(file_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE files SET deleted_at=datetime('now') WHERE id=?", (file_id,)); conn.commit()
    return {"id": file_id, "status": "deleted"}

@router.post("/api/files/{file_id}/restore")
def restore_file(file_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE files SET deleted_at=NULL WHERE id=?", (file_id,)); conn.commit()
    return {"id": file_id, "status": "restored"}

@router.get("/api/trash")
def trash():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM files WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC").fetchall()]
