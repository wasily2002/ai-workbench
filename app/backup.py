import os, shutil, time


def simple_backup(workspace):
    dst_dir = os.path.join(workspace, "backups")
    os.makedirs(dst_dir, exist_ok=True)
    out = os.path.join(dst_dir, f"metadata_{time.strftime('%Y%m%d_%H%M%S')}.db")
    src = os.path.join(workspace, "index", "metadata.db")
    if os.path.exists(src): shutil.copy2(src, out)
    return out
