import hashlib, os, mimetypes
from app.db import get_conn, DB_PATH
from app.parsers import parse_any
from app.indexer import index_file, index_filename


def _blob_path(sha):
    return os.path.join(os.path.dirname(DB_PATH), "..", "blobs", sha)


def import_file(path, source_type="manual", tenant_id="default", world_id=None):
    """导入文件。返回 file_id / chunks 等。

    v4.0：文件带 tenant_id，并按「世界图书馆」规则与世界联动 ——
    指定 world_id 时把文件加进该世界；否则若租户有默认图书馆且
    auto_include_new_files=1，则自动进默认图书馆。引用失败不影响导入本身。
    """
    if not os.path.isfile(path): return {"ok": False, "reason": "not_found"}
    with open(path, "rb") as f: data = f.read()
    sha = hashlib.sha256(data).hexdigest()
    blob_path = _blob_path(sha)
    os.makedirs(os.path.dirname(blob_path), exist_ok=True)
    if not os.path.exists(blob_path):
        with open(blob_path, "wb") as f: f.write(data)
    mime = mimetypes.guess_type(path)[0] or ""
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO blobs(sha256, ref_count, size, mime) VALUES (?, 0, ?, ?)",
                     (sha, len(data), mime))
        conn.execute("UPDATE blobs SET ref_count=ref_count+1 WHERE sha256=?", (sha,))
        cur = conn.execute(
            "INSERT INTO files(title, mime, source_type, original_path, tenant_id) VALUES (?,?,?,?,?)",
            (os.path.basename(path), mime, source_type, path, tenant_id or "default"))
        file_id = cur.lastrowid
        vcur = conn.execute("INSERT INTO file_versions(file_id, blob_sha256, size) VALUES (?,?,?)",
                            (file_id, sha, len(data)))
        version_id = vcur.lastrowid
        conn.execute("UPDATE files SET current_version_id=? WHERE id=?", (version_id, file_id))
        world_ref = None
        try:
            from app.world_library import add_file, auto_include_file
            if world_id:
                add_file(conn, world_id, file_id, None, "")
                world_ref = world_id
            else:
                world_ref = auto_include_file(conn, tenant_id or "default", file_id)
        except Exception:
            world_ref = None  # 059 未应用 / 世界不存在：不影响导入
        conn.commit()
    index_filename(file_id, os.path.basename(path), path)
    text = parse_any(path, mime)
    chunks = index_file(file_id, version_id, sha, text) if text else 0
    # R201：新入库的文件顺便进向量索引（后台线程，单文件 3–4 段约 1–2 s，不挂上传响应）。
    # 索引未建/模型不可用/被显式关掉时静默跳过——检索退回纯 FTS，不影响导入。
    try:
        from app import chunk_index
        if chunks and chunk_index.enabled():
            import threading
            threading.Thread(target=chunk_index.build, kwargs={"log": lambda *_: None},
                             daemon=True).start()
    except Exception:
        pass
    return {"ok": True, "file_id": file_id, "version_id": version_id, "sha": sha,
            "chunks": chunks, "tenant_id": tenant_id or "default", "world_id": world_ref}
