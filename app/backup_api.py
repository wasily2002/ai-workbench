import os, time
from fastapi import APIRouter
from app.backup import simple_backup
from app.config import settings
from app.backup_enc import encrypt_backup
router = APIRouter()

@router.post("/api/backups")
def backup():
    return {"path": simple_backup(settings.WORKBENCH_WORKSPACE)}

@router.post("/api/backups/encrypted")
def backup_enc():
    src = settings.WORKBENCH_WORKSPACE
    out_dir = os.path.join(src, "backups"); os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f"workbench_{time.strftime('%Y%m%d_%H%M%S')}.wbak")
    return encrypt_backup(src, out)
