import argparse, os, sys
sys.path.insert(0, os.getcwd())
from app.db import get_conn, DB_PATH
from app.parsers import parse_any
from app.indexer import index_file

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--drop", action="store_true")
    args = ap.parse_args()
    blob_dir = os.path.join(os.path.dirname(DB_PATH), "..", "blobs")
    with get_conn() as conn:
        if args.drop:
            conn.execute("DELETE FROM chunks"); conn.execute("DELETE FROM chunks_fts"); conn.commit()
        files = conn.execute("SELECT f.id, f.current_version_id, v.blob_sha256 FROM files f JOIN file_versions v ON v.id=f.current_version_id").fetchall()
        count = 0
        for f in files:
            path = os.path.join(blob_dir, f["blob_sha256"])
            if not os.path.exists(path): continue
            text = parse_any(path)
            if text: count += index_file(f["id"], f["current_version_id"], f["blob_sha256"], text)
    print(f"reindexed files={len(files)} chunks={count}")

if __name__ == "__main__": main()
