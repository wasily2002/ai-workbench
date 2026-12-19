import os

DEFAULT_EXCLUDE = {".git", "node_modules", "__pycache__", ".venv", "dist", "build"}
DEFAULT_EXTS = {".pdf", ".docx", ".md", ".txt", ".json", ".csv", ".png", ".jpg", ".jpeg"}


def scan_directory(root, exclude=None, exts=None, limit=500, dry_run=False, max_mb=50):
    exclude = exclude or DEFAULT_EXCLUDE
    exts = exts or DEFAULT_EXTS
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in exclude]
        for name in filenames:
            ext = os.path.splitext(name)[1].lower()
            if ext not in exts: continue
            path = os.path.join(dirpath, name)
            try: size_mb = os.path.getsize(path) / (1024 * 1024)
            except OSError: continue
            if size_mb > max_mb: continue
            found.append({"path": path, "size_mb": round(size_mb, 2), "ext": ext})
            if len(found) >= limit:
                return {"root": root, "count": len(found), "files": found, "truncated": True, "dry_run": dry_run}
    return {"root": root, "count": len(found), "files": found, "truncated": False, "dry_run": dry_run}
