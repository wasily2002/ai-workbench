import hashlib, os, mimetypes
from app.db import get_conn, DB_PATH
from app.parsers import parse_any
from app.indexer import index_file, index_filename


def _blob_path(sha):
    return os.path.join(os.path.dirname(DB_PATH), "..", "blobs", sha)


def import_file(path, source_type="manual"):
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
        cur = conn.execute("INSERT INTO files(title, mime, source_type, original_path) VALUES (?,?,?,?)",
                           (os.path.basename(path), mime, source_type, path))
        file_id = cur.lastrowid
        vcur = conn.execute("INSERT INTO file_versions(file_id, blob_sha256, size) VALUES (?,?,?)",
                            (file_id, sha, len(data)))
        version_id = vcur.lastrowid
        conn.execute("UPDATE files SET current_version_id=? WHERE id=?", (version_id, file_id))
        conn.commit()
    index_filename(file_id, os.path.basename(path), path)
    text = parse_any(path, mime)
    chunks = index_file(file_id, version_id, sha, text) if text else 0
    return {"ok": True, "file_id": file_id, "version_id": version_id, "sha": sha, "chunks": chunks}
