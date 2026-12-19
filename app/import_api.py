from fastapi import APIRouter
from app.scanner import scan_directory
from app.importer import import_file
router = APIRouter()

@router.post("/api/import/scan")
def scan(body: dict):
    return scan_directory(body.get("root", ""),
                          exclude=set(body.get("exclude") or []),
                          limit=int(body.get("limit", 500)),
                          dry_run=bool(body.get("dry_run", False)))

@router.post("/api/import/directory")
def import_directory(body: dict):
    result = scan_directory(body.get("root", ""), dry_run=False, limit=int(body.get("limit", 100)))
    imported = []
    for item in result["files"]:
        try: imported.append(import_file(item["path"], source_type="import"))
        except Exception as e: imported.append({"path": item["path"], "error": str(e)})
    return {"scanned": result["count"], "imported": imported}

@router.post("/api/files/import")
def api_import(body: dict):
    return import_file(body.get("path", ""),
                       source_type=body.get("source_type", "manual"),
                       tenant_id=body.get("tenant_id", "default"),
                       world_id=body.get("world_id"))
