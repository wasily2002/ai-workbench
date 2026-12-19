import json, uuid
from fastapi import APIRouter
from app.db import get_conn
router = APIRouter()


@router.post("/api/batch/tag")
def batch_tag(body: dict):
    ids = body.get("ids", []); tags = body.get("tags", [])
    token = str(uuid.uuid4())
    with get_conn() as conn:
        for fid in ids:
            for name in tags:
                r = conn.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()
                tag_id = r["id"] if r else conn.execute("INSERT INTO tags(name) VALUES (?)", (name,)).lastrowid
                conn.execute("INSERT OR IGNORE INTO file_tags(file_id, tag_id) VALUES (?,?)", (fid, tag_id))
        conn.execute("INSERT INTO operation_log(op_type, undo_token, payload_json, expires_at) VALUES (?,?,?,datetime('now', '+300 seconds'))",
                     ("batch_tag", token, json.dumps({"ids": ids, "tags": tags})))
        conn.commit()
    return {"undo_token": token, "affected": len(ids)}


@router.post("/api/batch/delete")
def batch_delete(body: dict):
    ids = body.get("ids", []); token = str(uuid.uuid4())
    with get_conn() as conn:
        for fid in ids:
            conn.execute("UPDATE files SET deleted_at=datetime('now') WHERE id=?", (fid,))
        conn.execute("INSERT INTO operation_log(op_type, undo_token, payload_json, expires_at) VALUES (?,?,?,datetime('now', '+300 seconds'))",
                     ("batch_delete", token, json.dumps({"ids": ids})))
        conn.commit()
    return {"undo_token": token, "affected": len(ids)}


@router.post("/api/batch/undo")
def batch_undo(body: dict):
    token = body.get("undo_token", "")
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM operation_log WHERE undo_token=? AND expires_at>datetime('now')", (token,)).fetchone()
        if not r: return {"ok": False, "reason": "expired_or_invalid"}
        payload = json.loads(r["payload_json"] or "{}")
        if r["op_type"] == "batch_delete":
            for fid in payload.get("ids", []):
                conn.execute("UPDATE files SET deleted_at=NULL WHERE id=?", (fid,))
        elif r["op_type"] == "batch_tag":
            for fid in payload.get("ids", []):
                for name in payload.get("tags", []):
                    conn.execute(
                        "DELETE FROM file_tags WHERE file_id=? AND tag_id IN (SELECT id FROM tags WHERE name=?)",
                        (fid, name))
        # 一次性 token：撤销成功后立即失效，避免同一 token 重复撤销
        conn.execute("UPDATE operation_log SET expires_at=datetime('now') WHERE undo_token=?", (token,))
        conn.commit()
    return {"ok": True, "undone": r["op_type"]}


@router.get("/api/batch/ops")
def batch_ops():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM operation_log ORDER BY id DESC LIMIT 100").fetchall()]
