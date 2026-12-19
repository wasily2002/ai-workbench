import json, os
from datetime import datetime
from app.db import get_conn
from app.config import settings


def export_all(out_path):
    manifest = {"exported_at": datetime.utcnow().isoformat() + "Z",
                "ai_generated": True, "ai_label": "AI 生成内容",
                "model": settings.LLM_MODEL, "files": [], "tags": [], "timeline": []}
    with get_conn() as conn:
        for r in conn.execute("SELECT id, title, mime, source_type, current_version_id FROM files WHERE deleted_at IS NULL").fetchall():
            manifest["files"].append(dict(r))
        for r in conn.execute("SELECT * FROM tags").fetchall(): manifest["tags"].append(dict(r))
        for r in conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT 200").fetchall():
            manifest["timeline"].append(dict(r))
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return {"path": out_path, "files": len(manifest["files"])}
