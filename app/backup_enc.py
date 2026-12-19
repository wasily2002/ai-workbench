"""备份加密：AES-256-GCM 打包整个工作区。

口径：
- 密钥优先取 `BACKUP_ENCRYPTION_KEY`（base64，解码后必须 32 字节），否则用本地
  `~/.ai-workbench/keys/backup.key`（首次自动生成，权限由宿主目录决定）；
- 打包时排除 `keys/` 与 `backups/`：密钥不能跟着备份一起被加密，否则加密形同虚设；
- 文件格式：12 字节 nonce + GCM 密文（含 tag），解密时按同一约定切开。
"""
import base64
import io
import os
import tarfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

KEY_PATH = os.path.expanduser("~/.ai-workbench/keys/backup.key")


def _load_key():
    """优先 BACKUP_ENCRYPTION_KEY（base64 32 字节），否则本地 key 文件。"""
    raw = settings.BACKUP_ENCRYPTION_KEY or os.getenv("BACKUP_ENCRYPTION_KEY", "")
    if raw:
        key = base64.b64decode(raw)
        if len(key) != 32:
            raise ValueError("BACKUP_ENCRYPTION_KEY must decode to 32 bytes")
        return key
    if not os.path.exists(KEY_PATH):
        os.makedirs(os.path.dirname(KEY_PATH), exist_ok=True)
        key = AESGCM.generate_key(bit_length=256)
        with open(KEY_PATH, "wb") as f:
            f.write(key)
        return key
    with open(KEY_PATH, "rb") as f:
        return f.read()


def _exclude_filter(tarinfo):
    """排除 keys / backups：避免密钥随备份一起被加密打包。"""
    parts = set(Path(tarinfo.name).parts)
    if parts & {"keys", "backups"}:
        return None
    return tarinfo


def encrypt_backup(src_dir, out_path, key=None):
    key = key or _load_key()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(src_dir, arcname=os.path.basename(src_dir.rstrip("/\\")), filter=_exclude_filter)
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, buf.getvalue(), None)
    with open(out_path, "wb") as f:
        f.write(nonce + ct)
    return {"path": out_path, "size": os.path.getsize(out_path)}


def decrypt_backup(bak_path, dst_dir, key=None):
    key = key or _load_key()
    with open(bak_path, "rb") as f:
        raw = f.read()
    nonce, ct = raw[:12], raw[12:]
    pt = AESGCM(key).decrypt(nonce, ct, None)
    os.makedirs(dst_dir, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(pt), mode="r:gz") as tar:
        try:
            tar.extractall(dst_dir, filter="data")  # py3.12+ 显式过滤，避免 3.14 行为变更告警
        except TypeError:
            tar.extractall(dst_dir)
    return {"dst": dst_dir}
