import io, os, tarfile
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_PATH = os.path.expanduser("~/.ai-workbench/keys/backup.key")


def _load_key():
    if not os.path.exists(KEY_PATH):
        os.makedirs(os.path.dirname(KEY_PATH), exist_ok=True)
        key = AESGCM.generate_key(bit_length=256)
        with open(KEY_PATH, "wb") as f: f.write(key)
        return key
    with open(KEY_PATH, "rb") as f: return f.read()


def encrypt_backup(src_dir, out_path, key=None):
    key = key or _load_key()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(src_dir, arcname=os.path.basename(src_dir.rstrip("/\\")))
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, buf.getvalue(), None)
    with open(out_path, "wb") as f: f.write(nonce + ct)
    return {"path": out_path, "size": os.path.getsize(out_path)}


def decrypt_backup(bak_path, dst_dir, key=None):
    key = key or _load_key()
    with open(bak_path, "rb") as f: raw = f.read()
    nonce, ct = raw[:12], raw[12:]
    pt = AESGCM(key).decrypt(nonce, ct, None)
    os.makedirs(dst_dir, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(pt), mode="r:gz") as tar:
        tar.extractall(dst_dir)
    return {"dst": dst_dir}
